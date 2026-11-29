"""Digital Studio render worker: marketing job -> reviewed-ready private MP4.

Run locally (one process is enough):
    python studio_worker.py --once        # reap, then render at most one job
    python studio_worker.py --loop        # keep polling
    python studio_worker.py --cleanup     # delete abandoned and expired objects

Correctness rules
- Claim: ``FOR UPDATE SKIP LOCKED`` on a due queued job, in one transaction that
  also creates the render attempt (its id is the fence) and sets a lease.
- Heartbeat, object-key recording and completion succeed only while
  ``current_attempt_id`` is this attempt, the job is ``processing`` and the lease
  has not expired. A worker that loses its lease stops and commits nothing.
- Reaper: an expired lease abandons the attempt and requeues the job with
  backoff, or fails it once ``attempts`` reaches ``max_attempts``.
- Output: one private key per attempt. The key is recorded before upload, the
  object is read back and hashed, and only then is the render committed as ready
  for review. A crash in between leaves an owned orphan that cleanup removes.

Safety: refuses a non-local database or S3 storage unless explicitly allowed.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import socket
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlparse
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from database import get_connection
from marketing_jobs import clean_error, record_transition, transition
from studio_render import placeholders
from studio_render.compose import ComposeError
from studio_render.pipeline import RENDERER_VERSION, RenderAborted, render_reel
from studio_render.script import ScriptError
from studio_render.storage_keys import render_key, parse_render_key
from studio_render.voice import VoiceError, make_provider
from studio_storage import StorageError, file_sha256, get_storage

log = logging.getLogger("leia.studio")
if not log.handlers:
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)
    log.propagate = False

LEASE_SECONDS = int(os.getenv("STUDIO_LEASE_SECONDS", "120"))
BACKOFF_BASE, BACKOFF_CAP = 60, 1800
FENCE = ("id = %s AND current_attempt_id = %s AND status = 'processing' "
         "AND locked_until > clock_timestamp()")


def event(name: str, **fields) -> None:
    """Structured log line: ids, counts and timings only (no names, phones or text)."""
    payload = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "event": name}
    payload.update({key: str(value) if isinstance(value, UUID) else value for key, value in fields.items()})
    log.info(json.dumps(payload, separators=(",", ":"), default=str))


class LeaseLost(RuntimeError):
    pass


class PermanentFailure(RuntimeError):
    pass


@dataclass
class Claim:
    job_id: UUID
    attempt_id: UUID
    attempt_no: int
    max_attempts: int
    property_id: UUID
    property_version: int
    snapshot: dict
    worker_id: str


def backoff_seconds(attempts: int, rng=random) -> int:
    base = min(BACKOFF_CAP, BACKOFF_BASE * 4 ** max(0, attempts - 1))
    return int(base * (1 + rng.uniform(0, 0.2)))


# ------------------------------------------------------------------ queue


def listing_eligible(cursor, property_id, property_version) -> str | None:
    """None when the listing is still approved, available and at this version."""
    row = cursor.execute(
        "SELECT status, availability, version FROM public.properties WHERE id = %s;", (property_id,),
    ).fetchone()
    if row is None:
        return "Listing no longer exists"
    if row["status"] != "approved" or row["availability"] != "available":
        return "Listing is no longer approved and available"
    if row["version"] != property_version:
        return "Listing changed after approval"
    return None


def claim(worker_id: str, lease: int = LEASE_SECONDS) -> Claim | None:
    with get_connection() as connection, connection.cursor() as cursor:
        while True:
            job = cursor.execute(
                """SELECT id, property_id, property_version, attempts, max_attempts, property_snapshot
                   FROM public.marketing_jobs
                   WHERE status = 'queued'
                     AND (next_attempt_at IS NULL OR next_attempt_at <= clock_timestamp())
                   ORDER BY created_at, id
                   FOR UPDATE SKIP LOCKED LIMIT 1;""",
            ).fetchone()
            if job is None:
                return None
            reason = listing_eligible(cursor, job["property_id"], job["property_version"])
            if reason is None:
                break
            transition(cursor, job["id"], "cancelled", reason=reason)
            event("job_cancelled_ineligible", job_id=job["id"])
        attempt_id = uuid4()
        # attempt_no keeps counting across render cycles (audit, unique per job);
        # ``attempts`` is the retry budget of the current cycle and resets on regenerate.
        attempt_no = cursor.execute(
            "SELECT coalesce(max(attempt_no), 0) + 1 AS n FROM public.marketing_renders WHERE job_id = %s;",
            (job["id"],)).fetchone()["n"]
        row = cursor.execute(
            """UPDATE public.marketing_jobs SET status = 'processing', attempts = attempts + 1,
                   current_attempt_id = %s, locked_by = %s,
                   locked_until = clock_timestamp() + make_interval(secs => %s),
                   next_attempt_at = NULL, version = version + 1, updated_at = clock_timestamp()
               WHERE id = %s RETURNING attempts;""",
            (attempt_id, worker_id, lease, job["id"]),
        ).fetchone()
        cursor.execute(
            """INSERT INTO public.marketing_renders
                   (id, job_id, property_id, property_version, attempt_no, worker_id, heartbeat_at)
               VALUES (%s, %s, %s, %s, %s, %s, clock_timestamp());""",
            (attempt_id, job["id"], job["property_id"], job["property_version"], attempt_no, worker_id),
        )
        record_transition(cursor, job["id"], "queued", "processing", None,
                          f"Render attempt {attempt_no} claimed (try {row['attempts']} of {job['max_attempts']})")
    found = Claim(job["id"], attempt_id, attempt_no, job["max_attempts"], job["property_id"],
                  job["property_version"], job["property_snapshot"], worker_id)
    event("claimed", job_id=found.job_id, attempt_id=attempt_id, attempt_no=found.attempt_no)
    return found


@contextmanager
def fenced(claim_: Claim):
    """A transaction holding the job row, only while this attempt owns a live lease."""
    with get_connection() as connection, connection.cursor() as cursor:
        row = cursor.execute(
            f"SELECT id FROM public.marketing_jobs WHERE {FENCE} FOR UPDATE;",
            (claim_.job_id, claim_.attempt_id),
        ).fetchone()
        if row is None:
            raise LeaseLost("Attempt no longer owns the job")
        yield cursor


def heartbeat(claim_: Claim, lease: int = LEASE_SECONDS) -> None:
    with fenced(claim_) as cursor:
        cursor.execute(
            "UPDATE public.marketing_jobs SET locked_until = clock_timestamp() + make_interval(secs => %s) "
            "WHERE id = %s;", (lease, claim_.job_id))
        cursor.execute("UPDATE public.marketing_renders SET heartbeat_at = clock_timestamp() WHERE id = %s;",
                       (claim_.attempt_id,))


def record_keys(claim_: Claim, object_key: str, captions_key: str) -> None:
    with fenced(claim_) as cursor:
        cursor.execute(
            """UPDATE public.marketing_renders SET object_key = %s, captions_key = %s
               WHERE id = %s AND status = 'running';""",
            (object_key, captions_key, claim_.attempt_id),
        )


def complete(claim_: Claim, *, sha256: str, size: int, result, fingerprint: str, duration_ms: int) -> None:
    with fenced(claim_) as cursor:
        updated = cursor.execute(
            """UPDATE public.marketing_renders SET status = 'succeeded', review_status = 'pending_review',
                   sha256 = %s, bytes = %s, qc = %s, script = %s, voice_provider = %s,
                   narration_chars = %s, narration_cost_micro_inr = %s, duration_ms = %s,
                   input_fingerprint = %s, finished_at = clock_timestamp()
               WHERE id = %s AND status = 'running' AND object_key IS NOT NULL RETURNING id;""",
            (sha256, size, Jsonb(result.report), Jsonb(result.script.to_dict()), result.voice,
             result.narration_chars, result.narration_cost_micro_inr, duration_ms, fingerprint,
             claim_.attempt_id),
        ).fetchone()
        if updated is None:
            raise LeaseLost("Render attempt is no longer running")
        cursor.execute(
            """UPDATE public.marketing_jobs SET status = 'awaiting_review', current_attempt_id = NULL,
                   locked_by = NULL, locked_until = NULL, last_error = NULL,
                   version = version + 1, updated_at = clock_timestamp()
               WHERE id = %s;""", (claim_.job_id,))
        record_transition(cursor, claim_.job_id, "processing", "awaiting_review", None,
                          f"Render attempt {claim_.attempt_no} ready for review")


def _requeue_or_fail(cursor, job, error: str, *, permanent: bool, render_status: str) -> str:
    cursor.execute(
        """UPDATE public.marketing_renders SET status = %s, error = %s, finished_at = clock_timestamp()
           WHERE id = %s AND status = 'running';""",
        (render_status, clean_error(error), job["current_attempt_id"]),
    )
    final = permanent or job["attempts"] >= job["max_attempts"]
    target = "failed" if final else "queued"
    cursor.execute(
        """UPDATE public.marketing_jobs SET status = %s, last_error = %s,
               next_attempt_at = CASE WHEN %s THEN NULL
                                      ELSE clock_timestamp() + make_interval(secs => %s) END,
               current_attempt_id = NULL, locked_by = NULL, locked_until = NULL,
               version = version + 1, updated_at = clock_timestamp()
           WHERE id = %s;""",
        (target, clean_error(error), final, backoff_seconds(job["attempts"]), job["id"]),
    )
    record_transition(cursor, job["id"], "processing", target, None, error)
    return target


def fail(claim_: Claim, error: str, *, permanent: bool) -> str | None:
    """Record a failed attempt. Returns the new job status, or None if the lease was lost."""
    try:
        with fenced(claim_) as cursor:
            job = cursor.execute(
                "SELECT id, attempts, max_attempts, current_attempt_id FROM public.marketing_jobs WHERE id = %s;",
                (claim_.job_id,)).fetchone()
            target = _requeue_or_fail(cursor, job, error, permanent=permanent, render_status="failed")
    except LeaseLost:
        return None
    event("failed", job_id=claim_.job_id, attempt_id=claim_.attempt_id, permanent=permanent, next=target,
          error_class=error.split(":", 1)[0][:60])
    return target


def abandon_own(claim_: Claim, reason: str) -> None:
    """After losing the lease: mark this attempt abandoned without touching the job."""
    with get_connection() as connection:
        connection.execute(
            """UPDATE public.marketing_renders SET status = 'abandoned', error = %s,
                   finished_at = clock_timestamp()
               WHERE id = %s AND status = 'running';""", (clean_error(reason), claim_.attempt_id))


def reap() -> int:
    """Expired leases: abandon the attempt, requeue with backoff or fail at the retry limit."""
    count = 0
    while True:
        with get_connection() as connection, connection.cursor() as cursor:
            job = cursor.execute(
                """SELECT id, attempts, max_attempts, current_attempt_id FROM public.marketing_jobs
                   WHERE status = 'processing' AND locked_until <= clock_timestamp()
                   FOR UPDATE SKIP LOCKED LIMIT 1;""").fetchone()
            if job is None:
                return count
            target = _requeue_or_fail(cursor, job, "Lease expired: worker stopped or crashed",
                                      permanent=False, render_status="abandoned")
        count += 1
        event("reaped", job_id=job["id"], attempt_id=job["current_attempt_id"], next=target)


# ------------------------------------------------------------------ render


class Heartbeat(threading.Thread):
    def __init__(self, claim_: Claim, lease: int = LEASE_SECONDS):
        super().__init__(daemon=True)
        self.claim_, self.lease = claim_, lease
        self.lost = threading.Event()
        self.stopped = threading.Event()

    def run(self):
        while not self.stopped.wait(max(2, self.lease // 4)):
            try:
                heartbeat(self.claim_, self.lease)
            except LeaseLost:
                self.lost.set()
                event("heartbeat_lost", job_id=self.claim_.job_id, attempt_id=self.claim_.attempt_id)
                return
            except psycopg.Error:
                continue  # transient; the lease still covers the next try

    def stop(self):
        self.stopped.set()


def materialize(claim_: Claim, storage, folder: Path) -> None:
    """Write the snapshot's media into ``folder`` as <media id>.<ext> for the renderer."""
    media = claim_.snapshot.get("media") or []
    stills = [item["id"] for item in media if item.get("kind") in ("cover", "photo")]
    if stills:
        with get_connection() as connection:
            rows = connection.execute(
                """SELECT id, content FROM public.property_media
                   WHERE property_id = %s AND id = ANY(%s::uuid[]);""",
                (claim_.property_id, stills)).fetchall()
        for row in rows:
            (folder / f"{row['id']}.jpg").write_bytes(bytes(row["content"]))
    for item in media:
        if item.get("kind") == "walkthrough":
            storage.download(f"walkthroughs/{item['id']}.mp4", folder / f"{item['id']}.mp4")


@dataclass
class Settings:
    logo: Path
    fonts_dir: Path
    voice: str
    recorded_root: Path | None = None
    allow_paid: bool = False

    @classmethod
    def from_env(cls):
        logo, fonts = os.getenv("STUDIO_LOGO_PATH"), os.getenv("LEIA_STUDIO_FONTS")
        voice = os.getenv("STUDIO_VOICE")
        if not (logo and fonts and voice):
            raise SystemExit("Set STUDIO_LOGO_PATH, LEIA_STUDIO_FONTS and STUDIO_VOICE.")
        root = os.getenv("STUDIO_RECORDED_DIR")
        return cls(Path(logo), Path(fonts), voice, Path(root) if root else None,
                   os.getenv("STUDIO_ALLOW_PAID") == "1")


def fingerprint(claim_: Claim, settings: Settings, result) -> str:
    import hashlib

    data = {"snapshot": claim_.snapshot, "script": result.script.to_dict(), "voice": result.voice,
            "logo": file_sha256(settings.logo), "renderer": RENDERER_VERSION}
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def process(claim_: Claim, storage, settings: Settings, *, lease: int = LEASE_SECONDS, hooks=None) -> str:
    """Render, upload, verify and commit one claimed attempt. Returns the outcome."""
    hooks = hooks or {}
    started = time.monotonic()
    beat = Heartbeat(claim_, lease)
    beat.start()
    try:
        with TemporaryDirectory(prefix="leia-studio-") as temp:
            folder = Path(temp)
            media_dir = folder / "media"
            media_dir.mkdir()
            materialize(claim_, storage, media_dir)
            if not settings.logo.is_file():
                raise PermanentFailure("Logo file is missing")
            recorded = (settings.recorded_root / str(claim_.property_id)) if settings.recorded_root else None
            provider = make_provider(settings.voice, recorded_dir=recorded, allow_paid=settings.allow_paid)
            test_assets = placeholders.is_placeholder(settings.logo) or bool(claim_.snapshot.get("_test_fixture"))
            result = render_reel(claim_.snapshot, media_dir=media_dir, logo=settings.logo,
                                 fonts_dir=settings.fonts_dir, provider=provider, run_dir=folder / "out",
                                 test_assets=test_assets, should_abort=beat.lost.is_set)
            if not result.report["passed"]:
                failed = [c["check"] for c in result.report["checks"] if not c["pass"]]
                raise PermanentFailure("QC failed: " + ", ".join(failed))
            if beat.lost.is_set():
                raise LeaseLost("Lease lost during render")

            sha, size = file_sha256(result.output), result.output.stat().st_size
            key = render_key(claim_.job_id, claim_.attempt_id, "mp4")
            captions_key = render_key(claim_.job_id, claim_.attempt_id, "srt")
            record_keys(claim_, key, captions_key)  # ownership is known before any upload
            storage.put_file(key, result.output, "video/mp4", sha)
            storage.put_file(captions_key, result.captions, "application/x-subrip", file_sha256(result.captions))
            if "after_upload" in hooks:
                hooks["after_upload"]()  # tests: simulate a crash here
            stored_sha, stored_size = storage.sha256(key)  # read back and hash
            if (stored_sha, stored_size) != (sha, size):
                raise StorageError("Uploaded object does not match the rendered file")
            event("upload_verified", job_id=claim_.job_id, attempt_id=claim_.attempt_id, bytes=size)
            if "before_commit" in hooks:
                hooks["before_commit"]()
            elapsed = int((time.monotonic() - started) * 1000)
            complete(claim_, sha256=sha, size=size, result=result,
                     fingerprint=fingerprint(claim_, settings, result), duration_ms=elapsed)
        event("completed", job_id=claim_.job_id, attempt_id=claim_.attempt_id, duration_ms=elapsed,
              narration_chars=result.narration_chars, cost_micro_inr=result.narration_cost_micro_inr)
        return "awaiting_review"
    except (LeaseLost, RenderAborted) as error:
        abandon_own(claim_, f"Lease lost: {error}")
        event("stale_attempt", job_id=claim_.job_id, attempt_id=claim_.attempt_id)
        return "lease_lost"
    except (PermanentFailure, ScriptError, ComposeError, VoiceError) as error:
        return fail(claim_, f"{type(error).__name__}: {error}", permanent=True) or "lease_lost"
    except Exception as error:  # noqa: BLE001 - transient: storage, database, FFmpeg
        return fail(claim_, f"{type(error).__name__}: {error}", permanent=False) or "lease_lost"
    finally:
        beat.stop()


# ------------------------------------------------------------------ cleanup


def cleanup(storage, *, abandoned_grace=timedelta(hours=1), orphan_grace=timedelta(hours=24),
            retention=timedelta(days=30), now: datetime | None = None) -> dict:
    """Delete objects no attempt can still use. Never touches running attempts or
    renders that are pending review or approved (available for preview/download)."""
    now = now or datetime.now(timezone.utc)
    counts = {"kept": 0, "deleted": 0}
    objects = list(storage.list("renders/"))
    attempts = {parsed[1] for parsed in (parse_render_key(o.key) for o in objects) if parsed}
    rows = {}
    if attempts:
        with get_connection() as connection:
            for row in connection.execute(
                    """SELECT id, status, review_status, finished_at, reviewed_at, purged_at
                       FROM public.marketing_renders WHERE id = ANY(%s::uuid[]);""",
                    (list(attempts),)).fetchall():
                rows[row["id"]] = row
    for item in objects:
        parsed = parse_render_key(item.key)
        row = rows.get(parsed[1]) if parsed else None
        delete, purge = should_delete(row, item.last_modified, now, abandoned_grace, orphan_grace, retention)
        if not delete:
            counts["kept"] += 1
            continue
        storage.delete(item.key)
        counts["deleted"] += 1
        if purge:
            with get_connection() as connection:
                connection.execute(
                    "UPDATE public.marketing_renders SET purged_at = clock_timestamp() "
                    "WHERE id = %s AND purged_at IS NULL;", (row["id"],))
    event("cleanup", **counts)
    return counts


def should_delete(row, last_modified, now, abandoned_grace, orphan_grace, retention) -> tuple[bool, bool]:
    """(delete the object?, mark the render purged?)"""
    if row is None:
        return now - last_modified > orphan_grace, False
    if row["status"] == "running":
        return False, False
    if row["status"] in ("abandoned", "failed"):
        finished = row["finished_at"] or last_modified
        return now - finished > abandoned_grace, True
    if row["review_status"] in ("pending_review", "approved"):
        return False, False
    if row["review_status"] in ("rejected", "superseded"):
        reviewed = row["reviewed_at"] or last_modified
        return now - reviewed > retention, True
    return False, False


# ------------------------------------------------------------------ CLI


def check_targets(allow_remote_db: bool, allow_remote_storage: bool) -> None:
    host = urlparse(os.getenv("DATABASE_URL", "")).hostname or ""
    if host not in ("localhost", "127.0.0.1", "::1") and not allow_remote_db:
        raise SystemExit("Refusing a non-local DATABASE_URL. Pass --allow-remote-database once approved.")
    if os.getenv("STUDIO_STORAGE", "").lower() != "local" and not allow_remote_storage:
        raise SystemExit("Refusing remote storage. Set STUDIO_STORAGE=local or pass --allow-remote-storage.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--loop", action="store_true")
    mode.add_argument("--reap", action="store_true")
    mode.add_argument("--cleanup", action="store_true")
    parser.add_argument("--poll-seconds", type=float, default=10.0)
    parser.add_argument("--worker-id", default=f"{socket.gethostname()}-{os.getpid()}"[:100])
    parser.add_argument("--allow-remote-database", action="store_true")
    parser.add_argument("--allow-remote-storage", action="store_true")
    args = parser.parse_args(argv)
    check_targets(args.allow_remote_database, args.allow_remote_storage)
    storage = get_storage()
    if args.cleanup:
        print(cleanup(storage))
        return 0
    if args.reap:
        print({"reaped": reap()})
        return 0
    settings = Settings.from_env()
    while True:
        reap()
        found = claim(args.worker_id)
        if found:
            outcome = process(found, storage, settings)
            print(f"{found.job_id}: {outcome}")
        if args.once:
            return 0
        if not found:
            time.sleep(args.poll_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
