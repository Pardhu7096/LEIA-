"""Digital Studio review: preview, approve, reject, regenerate and download renders.

Roles
- Admin: list renders, preview or download any render that is pending review or
  approved, approve, reject, regenerate, view metrics.
- Agent: list renders of their own listings; preview/download only the approved
  render of their own listing.

Every media link re-checks that the listing is still approved, available and at
the render's version, that its snapshot media still exist and that the agent's
verified phone has not changed. Links expire after ``LINK_TTL_SECONDS`` (5 min).
An R2 presigned URL cannot be revoked, so it stays usable for at most 5 minutes
after a listing is withdrawn; local links re-check eligibility on every fetch.
Approval is not publishing: posting stays manual.

A reel counts as publishable only while its listing version is verified (see
``studio_provenance``). This is re-checked on every list, approval and link; a
reel without the banner whose listing is not verified cannot be approved or opened.
"""

from __future__ import annotations

import os
from typing import Literal
from urllib.parse import urlparse
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from psycopg import sql

from auth import require_admin, require_staff
from database import get_connection
from marketing_jobs import JobConflict, JobNotFound, read_job, scope, transition
from studio_eligibility import listing_problem, media_problem, phone_problem
from studio_provenance import publication_problem, unconfirmable_problem, verification
from studio_render.storage_keys import parse_render_key
from studio_storage import LINK_TTL_SECONDS, LocalStorage, StorageError, disposition, get_storage, verify_local

router = APIRouter(prefix="/staff/marketing", tags=["Digital Studio"])
files_router = APIRouter(tags=["Digital Studio"])
NO_STORE = {"Cache-Control": "no-store"}
AVAILABLE = ("pending_review", "approved")

# Banner shown on /studio/ so a local demo is never mistaken for the shared server.
# Local databases are always labelled local; STUDIO_ENVIRONMENT names a remote one.
ENVIRONMENTS = {
    "local-demo": "LOCAL DEMO: fictional data on this computer. Not staging.",
    "local": "LOCAL: a database on this computer. Not staging.",
    "staging": "STAGING: real listings. Internal review only; nothing is published.",
    "production": "PRODUCTION",
    "unlabelled": "Shared server: environment not labelled (set STUDIO_ENVIRONMENT).",
}


def studio_environment() -> str:
    url = urlparse(os.getenv("DATABASE_URL", ""))
    if url.hostname in ("localhost", "127.0.0.1", "::1"):
        return "local-demo" if "demo" in (url.path or "") else "local"
    explicit = os.getenv("STUDIO_ENVIRONMENT", "").strip().lower()
    return explicit if explicit in ("staging", "production") else "unlabelled"


class Approve(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1, le=2147483647)
    replace: bool = False


class Reject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1, le=2147483647)
    regenerate: bool = False
    note: str | None = Field(default=None, max_length=500)


class JobVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1, le=2147483647)


class VerifyListing(BaseModel):
    """Every statement must be confirmed explicitly; there are no defaults."""
    model_config = ConfigDict(extra="forbid")
    property_is_real: Literal[True]
    media_is_authentic: Literal[True]
    facts_checked: Literal[True]
    evidence: Literal["site_visit", "owner_documents", "site_visit_and_documents"]


class LinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purpose: Literal["preview", "download"]


RENDER_FIELDS = sql.SQL("""
    r.id, r.job_id, r.property_id, r.property_version, r.attempt_no, r.status, r.review_status,
    r.bytes, r.voice_provider, r.narration_chars, r.narration_cost_micro_inr, r.duration_ms,
    r.error, r.started_at, r.finished_at, r.reviewed_at, r.review_note,
    r.qc ->> 'verdict' AS qc_verdict, (r.qc -> 'passed') = 'true'::jsonb AS qc_passed,
    -- Publishable only if this renderer recorded that it left the banner out for a verified
    -- listing. Reels made before migration 022 have no such record and never qualify.
    ((r.qc -> 'publishable') = 'true'::jsonb AND (r.qc -> 'banner') = 'false'::jsonb
        AND (r.qc -> 'publication_block') = 'null'::jsonb) IS TRUE AS publishable,
    (((r.qc -> 'banner') = 'true'::jsonb) IS TRUE
        OR coalesce(r.qc ->> 'verdict', '') LIKE 'INTERNAL TEST ONLY: uses placeholder%%') AS has_banner,
    (r.qc ->> 'timeline_seconds')::float AS seconds,
    r.purged_at IS NOT NULL AS purged""")


def render_row(cursor, render_id, user, *, lock=False):
    condition, params = scope(user)
    row = cursor.execute(
        sql.SQL("""SELECT {}, r.object_key, p.created_by AS listing_agent
                   FROM public.marketing_renders AS r
                   JOIN public.properties AS p ON p.id = r.property_id
                   WHERE r.id = %s AND {} {}""").format(
            RENDER_FIELDS, condition, sql.SQL("FOR UPDATE OF r" if lock else "")),
        (render_id, *params),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Render not found.")
    return row


def public(row) -> dict:
    return {key: value for key, value in row.items() if key not in ("object_key", "listing_agent")}


def eligibility(cursor, render) -> str | None:
    """None when the render may still be reviewed or shared."""
    row = cursor.execute(
        """SELECT p.status, p.availability, p.version, j.property_id, j.property_snapshot AS snapshot
           FROM public.marketing_jobs AS j
           JOIN public.properties AS p ON p.id = j.property_id
           WHERE j.id = %s;""", (render["job_id"],)).fetchone()
    if row is None or row["status"] != "approved" or row["availability"] != "available":
        return "This listing is no longer approved and available."
    if row["version"] != render["property_version"]:
        return "This listing changed after the reel was rendered."
    snapshot = row["snapshot"] or {}
    return (phone_problem(cursor, row["property_id"], snapshot)
            or media_problem(cursor, row["property_id"], snapshot)
            or _unverified(cursor, render, snapshot))


def _unverified(cursor, render, snapshot) -> str | None:
    """A reel without the banner needs a listing that is verified right now, and must have been
    rendered under that check: older reels are refused even if the listing is confirmed later."""
    if render["status"] != "succeeded" or render["has_banner"]:
        return None
    if not render["publishable"]:
        return "This reel was made before listings were verified. Render it again."
    problem = publication_problem(cursor, render["property_id"], render["property_version"], snapshot)
    return f"This reel cannot be published: {problem}." if problem else None


@router.get("/studio/environment")
def environment(response: Response):
    """Public, label only: never the database host, name or any credential."""
    response.headers.update(NO_STORE)
    name = studio_environment()
    return {"environment": name, "label": ENVIRONMENTS[name]}


@router.get("/jobs/{job_id}/renders")
def list_renders(job_id: UUID, response: Response, user=Depends(require_staff)):
    response.headers.update(NO_STORE)
    condition, params = scope(user)
    with get_connection() as connection, connection.cursor() as cursor:
        rows = cursor.execute(
            sql.SQL("""SELECT {} FROM public.marketing_renders AS r
                       JOIN public.properties AS p ON p.id = r.property_id
                       WHERE r.job_id = %s AND {} ORDER BY r.attempt_no DESC;""").format(
                RENDER_FIELDS, condition),
            (job_id, *params)).fetchall()
        for row in rows:
            if row["status"] == "succeeded" and not row["has_banner"]:
                problem = eligibility(cursor, row)
                if problem:
                    row["qc_verdict"] = problem
                row["publishable"] = bool(row["publishable"] and not problem and row["review_status"] in AVAILABLE)
    return rows


def _verification_state(cursor, job) -> dict:
    found = verification(cursor, job["property_id"], job["property_version"])
    stale = listing_problem(cursor, job["property_id"], job["property_version"])
    problem = stale or publication_problem(cursor, job["property_id"], job["property_version"],
                                           job["property_snapshot"])
    return {"verified": problem is None, "problem": problem,
            "can_verify": stale is None
            and unconfirmable_problem(cursor, job["property_id"], job["property_snapshot"]) is None,
            **(found or {"evidence": None, "verified_at": None, "verified_by": None})}


def _verification_job(cursor, job_id, *, lock=False):
    """With ``lock``, confirming and withdrawing wait for a running approval or render commit of
    this job, and the other way round. Listing first, then job: the order the CRM uses."""
    if lock:
        cursor.execute("""SELECT p.id FROM public.properties AS p JOIN public.marketing_jobs AS j
                          ON j.property_id = p.id WHERE j.id = %s FOR SHARE OF p;""", (job_id,))
        _job_for_update(cursor, job_id)
    job = cursor.execute("""SELECT id, property_id, property_version, property_snapshot
                            FROM public.marketing_jobs WHERE id = %s;""", (job_id,)).fetchone()
    if job is None:
        raise HTTPException(404, "Marketing job not found.")
    return job


@router.get("/jobs/{job_id}/verification")
def get_verification(job_id: UUID, response: Response, user=Depends(require_admin)):
    response.headers.update(NO_STORE)
    with get_connection() as connection, connection.cursor() as cursor:
        return _verification_state(cursor, _verification_job(cursor, job_id))


@router.put("/jobs/{job_id}/verification")
def verify_listing(job_id: UUID, payload: VerifyListing, response: Response, user=Depends(require_admin)):
    """An admin confirms this approved listing version is real. Fictional data is always refused."""
    response.headers.update(NO_STORE)
    with get_connection() as connection, connection.cursor() as cursor:
        job = _verification_job(cursor, job_id, lock=True)
        problem = (listing_problem(cursor, job["property_id"], job["property_version"])
                   or unconfirmable_problem(cursor, job["property_id"], job["property_snapshot"]))
        if problem:
            raise HTTPException(409, f"This listing cannot be verified: {problem}.")
        if cursor.execute("SELECT to_regclass('public.studio_listing_verifications') AS t;").fetchone()["t"] is None:
            raise HTTPException(503, "Listing verification is not set up yet (migration 022).")
        _withdraw(cursor, job, user)  # a new confirmation replaces the active one; history is kept
        cursor.execute(
            """INSERT INTO public.studio_listing_verifications (property_id, property_version, evidence, verified_by)
               VALUES (%s, %s, %s, %s);""",
            (job["property_id"], job["property_version"], payload.evidence, user["id"]))
        return _verification_state(cursor, job)


@router.delete("/jobs/{job_id}/verification")
def revoke_verification(job_id: UUID, response: Response, user=Depends(require_admin)):
    """Takes effect at once: reels without the banner can no longer be approved or opened."""
    response.headers.update(NO_STORE)
    with get_connection() as connection, connection.cursor() as cursor:
        job = _verification_job(cursor, job_id, lock=True)
        if cursor.execute("SELECT to_regclass('public.studio_listing_verifications') AS t;").fetchone()["t"]:
            _withdraw(cursor, job, user)
        return _verification_state(cursor, job)


def _withdraw(cursor, job, user) -> None:
    cursor.execute(
        """UPDATE public.studio_listing_verifications SET revoked_at = clock_timestamp(), revoked_by = %s
           WHERE property_id = %s AND property_version = %s AND revoked_at IS NULL;""",
        (user["id"], job["property_id"], job["property_version"]))


def _job_for_update(cursor, job_id):
    return cursor.execute(
        "SELECT id, status, version, property_id, property_version FROM public.marketing_jobs "
        "WHERE id = %s FOR UPDATE;", (job_id,)).fetchone()


def _approved_render(cursor, render):
    return cursor.execute(
        """SELECT id FROM public.marketing_renders
           WHERE property_id = %s AND property_version = %s AND review_status = 'approved' AND id <> %s
           FOR UPDATE;""", (render["property_id"], render["property_version"], render["id"])).fetchone()


@router.post("/renders/{render_id}/approve")
def approve_render(render_id: UUID, payload: Approve, response: Response, user=Depends(require_admin)):
    response.headers.update(NO_STORE)
    with get_connection() as connection, connection.cursor() as cursor:
        peek = render_row(cursor, render_id, user)
        job = _job_for_update(cursor, peek["job_id"])  # serialises all review actions on this job
        render = render_row(cursor, render_id, user, lock=True)
        if render["review_status"] == "approved":
            # A repeat is harmless, but must not report success for a reel that may no longer be used.
            problem = eligibility(cursor, render)
            if problem:
                raise HTTPException(409, problem)
            return {"render": public(render), "job": read_job(cursor, job["id"], user), "changed": False}
        if job["version"] != payload.version:
            raise HTTPException(409, "This marketing job changed. Refresh it and try again.")
        if job["status"] != "awaiting_review" or render["review_status"] != "pending_review":
            raise HTTPException(409, "Only a render awaiting review can be approved.")
        if not render["qc_passed"]:
            raise HTTPException(409, "This render failed automated checks.")
        problem = eligibility(cursor, render)
        if problem:
            raise HTTPException(409, problem)
        current = _approved_render(cursor, render)
        if current and not payload.replace:
            raise HTTPException(409, "Another render is approved for this listing version. "
                                     "Approve with replace to supersede it.")
        if current:
            cursor.execute(
                """UPDATE public.marketing_renders SET review_status = 'superseded',
                       review_note = %s, reviewed_by = %s, reviewed_at = clock_timestamp()
                   WHERE id = %s;""", (f"Replaced by render {render_id}", user["id"], current["id"]))
        cursor.execute(
            """UPDATE public.marketing_renders SET review_status = 'approved', reviewed_by = %s,
                   reviewed_at = clock_timestamp() WHERE id = %s;""", (user["id"], render_id))
        transition(cursor, job["id"], "approved", actor_id=user["id"],
                   reason="Render approved" + (" (replacement)" if current else ""))
        return {"render": public(render_row(cursor, render_id, user)),
                "job": read_job(cursor, job["id"], user), "changed": True}


@router.post("/renders/{render_id}/reject")
def reject_render(render_id: UUID, payload: Reject, response: Response, user=Depends(require_admin)):
    response.headers.update(NO_STORE)
    with get_connection() as connection, connection.cursor() as cursor:
        peek = render_row(cursor, render_id, user)
        job = _job_for_update(cursor, peek["job_id"])
        render = render_row(cursor, render_id, user, lock=True)
        if render["review_status"] == "rejected":
            return {"render": public(render), "job": read_job(cursor, job["id"], user), "changed": False}
        if job["version"] != payload.version:
            raise HTTPException(409, "This marketing job changed. Refresh it and try again.")
        if job["status"] != "awaiting_review" or render["review_status"] != "pending_review":
            raise HTTPException(409, "Only a render awaiting review can be rejected.")
        cursor.execute(
            """UPDATE public.marketing_renders SET review_status = 'rejected', review_note = %s,
                   reviewed_by = %s, reviewed_at = clock_timestamp() WHERE id = %s;""",
            (payload.note, user["id"], render_id))
        if payload.regenerate:
            target, reason = "queued", "Render rejected; regenerating"
        elif _approved_render(cursor, render):
            target, reason = "approved", "Replacement rejected; the approved render stays current"
        else:
            target, reason = "cancelled", "Render rejected"
        transition(cursor, job["id"], target, actor_id=user["id"], reason=reason)
        return {"render": public(render_row(cursor, render_id, user)),
                "job": read_job(cursor, job["id"], user), "changed": True}


@router.post("/jobs/{job_id}/regenerate")
def regenerate(job_id: UUID, payload: JobVersion, response: Response, user=Depends(require_admin)):
    """approved -> queued. The approved render stays current until a replacement is approved."""
    response.headers.update(NO_STORE)
    with get_connection() as connection, connection.cursor() as cursor:
        job = _job_for_update(cursor, job_id)
        if job is None:
            raise HTTPException(404, "Marketing job not found.")
        if job["status"] != "approved":
            raise HTTPException(409, "Only an approved job can be regenerated. Use retry for failed jobs.")
        try:
            transition(cursor, job_id, "queued", actor_id=user["id"], version=payload.version,
                       reason="Regenerate requested; approved render kept until replaced")
        except (JobConflict, JobNotFound) as error:
            raise HTTPException(409, str(error) or "Conflict") from None
        return read_job(cursor, job_id, user)


def _filename(render) -> str:
    prefix = "" if render["publishable"] else "INTERNAL-TEST-"
    return (f"{prefix}leia-{str(render['property_id'])[:8]}-v{render['property_version']}"
            f"-{str(render['id'])[:8]}.mp4")


@router.post("/renders/{render_id}/link")
def media_link(render_id: UUID, payload: LinkRequest, response: Response, user=Depends(require_staff)):
    response.headers.update(NO_STORE)
    with get_connection() as connection, connection.cursor() as cursor:
        render = render_row(cursor, render_id, user)
        if render["status"] != "succeeded" or render["purged"] or not render["object_key"]:
            raise HTTPException(409, "This render has no stored video.")
        allowed = AVAILABLE if user["role"] == "admin" else ("approved",)
        if render["review_status"] not in allowed:
            raise HTTPException(403 if user["role"] != "admin" else 409,
                                "Only approved reels can be shared." if user["role"] != "admin"
                                else "This render is no longer available.")
        problem = eligibility(cursor, render)
        if problem:
            raise HTTPException(409, problem)
    try:
        url, expires = get_storage().signed_url(
            render["object_key"], kind="attachment" if payload.purpose == "download" else "inline",
            filename=_filename(render), ttl=LINK_TTL_SECONDS)
    except StorageError as error:
        raise HTTPException(503, str(error)) from None
    return {"url": url, "expires_at": expires, "ttl_seconds": LINK_TTL_SECONDS,
            "filename": _filename(render), "internal_test": not render["publishable"]}


@files_router.get("/studio-files/{token}")
def local_file(token: str):
    """Serves local-storage links. Re-checks eligibility on every fetch."""
    try:
        storage = get_storage()
        if not isinstance(storage, LocalStorage):
            raise StorageError("Not available")
        data = verify_local(token)
    except StorageError:
        raise HTTPException(404, "Link not found or expired.") from None
    parsed = parse_render_key(data["k"])
    if parsed is None or parsed[2] != "mp4":
        raise HTTPException(404, "Link not found or expired.")
    with get_connection() as connection, connection.cursor() as cursor:
        render = cursor.execute(
            sql.SQL("SELECT {}, r.object_key FROM public.marketing_renders AS r "
                    "WHERE r.id = %s AND r.object_key = %s;").format(RENDER_FIELDS),
            (parsed[1], data["k"])).fetchone()
        if render is None or render["review_status"] not in AVAILABLE or render["purged"] \
                or eligibility(cursor, render):
            raise HTTPException(404, "Link not found or expired.")
    path = storage.path(data["k"])
    if not path.is_file():
        raise HTTPException(404, "Link not found or expired.")
    return FileResponse(path, media_type="video/mp4", headers={
        "Content-Disposition": disposition(data["d"], data["n"]),
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/studio/metrics")
def metrics(response: Response, user=Depends(require_admin)):
    """Queue depth, render durations, failure rate and narration cost (no listing data)."""
    response.headers.update(NO_STORE)
    with get_connection() as connection, connection.cursor() as cursor:
        queue = cursor.execute(
            """SELECT
                 count(*) FILTER (WHERE status = 'queued') AS queued,
                 count(*) FILTER (WHERE status = 'queued' AND (next_attempt_at IS NULL
                                  OR next_attempt_at <= clock_timestamp())) AS queued_due,
                 count(*) FILTER (WHERE status = 'processing') AS processing,
                 count(*) FILTER (WHERE status = 'awaiting_review') AS awaiting_review,
                 count(*) FILTER (WHERE status = 'failed') AS failed,
                 extract(epoch FROM clock_timestamp() - min(created_at) FILTER (WHERE status = 'queued'))
                     AS oldest_queued_seconds
               FROM public.marketing_jobs;""").fetchone()
        renders = cursor.execute(
            """SELECT
                 count(*) FILTER (WHERE status = 'succeeded') AS succeeded_7d,
                 count(*) FILTER (WHERE status IN ('failed', 'abandoned')) AS failed_7d,
                 percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms) AS p50_ms,
                 percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms
               FROM public.marketing_renders
               WHERE started_at > clock_timestamp() - interval '7 days';""").fetchone()
        month = cursor.execute(
            """SELECT coalesce(sum(narration_chars), 0) AS chars,
                      coalesce(sum(narration_cost_micro_inr), 0) AS cost_micro_inr
               FROM public.marketing_renders
               WHERE started_at >= date_trunc('month', clock_timestamp());""").fetchone()
    finished = (renders["succeeded_7d"] or 0) + (renders["failed_7d"] or 0)
    return {
        "queue": queue,
        "renders_7d": {**renders, "failure_rate": round(renders["failed_7d"] / finished, 3) if finished else None},
        "narration_month": {"chars": int(month["chars"]),
                            "estimated_inr": round(float(month["cost_micro_inr"]) / 1e6, 2)},
    }
