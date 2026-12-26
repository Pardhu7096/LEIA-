import re
from datetime import date
from typing import Literal
from uuid import UUID, uuid4

import marketing_jobs

from auth import require_admin, require_staff
from database import get_connection
from fastapi import APIRouter, Depends, HTTPException, Response
from marketing_jobs import enqueue_on_publish
from marketing_jobs import transition as marketing_transition
from property_models import (
    PROJECT_FACT_FIELDS,
    PropertyDetails,
    PropertyDraft,
    PropertySummary,
    PropertyUpdate,
)
from psycopg import sql
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/staff/properties", tags=["Agent CRM"])
builders_router = APIRouter(prefix="/staff/builders", tags=["Agent CRM"])
PRIVATE_FIELDS = ("owner_name", "owner_phone", "listing_consent", "agent_notes")
# Field names come exclusively from our model, never from request-controlled SQL.
PUBLIC_FIELDS = tuple(
    name for name in PropertyDraft.model_fields if name not in PRIVATE_FIELDS
)
SUMMARY_FIELDS = (
    "id",
    "title",
    "property_type",
    "price",
    "locality",
    "city",
    "status",
    "availability",
    "created_at",
    "updated_at",
    "version",
)
# builder_name is not a column: it is stored as builders.id in properties.builder_id.
COLUMN_FIELDS = tuple("builder_id" if name == "builder_name" else name for name in PUBLIC_FIELDS)
DETAIL_FIELDS = (
    "id",
    "created_by",
    *PUBLIC_FIELDS,
    "status",
    "availability",
    "created_at",
    "updated_at",
    "version",
)


# Why an admin sent this draft back. Null once it is resubmitted; the audit row stays.
CORRECTION_REASON = sql.SQL("""CASE WHEN p.status = 'draft' THEN (
    SELECT CASE WHEN e.action = 'returned' THEN e.reason END
    FROM public.property_lifecycle_events AS e
    WHERE e.property_id = p.id AND e.action IN ('returned', 'reopened')
    ORDER BY e.to_version DESC LIMIT 1) END AS correction_reason""")


def columns(names, alias=None):
    return sql.SQL(", ").join(
        sql.Identifier(alias, name) if alias else sql.Identifier(name) for name in names
    )


def save_private_details(cursor, property_id, payload):
    cursor.execute(
        """
        INSERT INTO public.property_private_details AS current (
            property_id, owner_name, owner_phone, listing_consent,
            consent_recorded_at, agent_notes
        ) VALUES (%s, %s, %s, %s,
            CASE WHEN %s THEN CURRENT_TIMESTAMP ELSE NULL END, %s)
        ON CONFLICT (property_id) DO UPDATE SET
            owner_name = EXCLUDED.owner_name,
            owner_phone = EXCLUDED.owner_phone,
            listing_consent = EXCLUDED.listing_consent,
            consent_recorded_at = CASE
                WHEN NOT EXCLUDED.listing_consent THEN NULL
                WHEN current.listing_consent THEN current.consent_recorded_at
                ELSE CURRENT_TIMESTAMP END,
            agent_notes = EXCLUDED.agent_notes;
        """,
        (
            property_id,
            payload.owner_name,
            payload.owner_phone,
            payload.listing_consent,
            payload.listing_consent,
            payload.agent_notes,
        ),
    )


def read_details(cursor, property_id, user):
    cursor.execute(
        sql.SQL("""
            SELECT {}, {}, b.name AS builder_name, d.owner_name, d.owner_phone,
                COALESCE(d.listing_consent, FALSE) AS listing_consent, d.agent_notes
            FROM public.properties AS p
            LEFT JOIN public.builders AS b ON b.id = p.builder_id
            LEFT JOIN public.property_private_details AS d ON d.property_id = p.id
            WHERE p.id = %s AND (p.created_by = %s OR %s = 'admin');
        """).format(columns([name for name in DETAIL_FIELDS if name != "builder_name"], "p"), CORRECTION_REASON),
        (property_id, user["id"], user["role"]),
    )
    record = cursor.fetchone()
    if record is None:
        # Do not disclose whether another agent's property exists.
        raise HTTPException(status_code=404, detail="Property not found.")
    return record


LOCATION_META_FIELDS = ("location_source", "location_accuracy_m", "location_captured_at")
COORDINATE_TOLERANCE = 1e-9


def same_coordinates(stored, payload) -> bool:
    if stored["latitude"] is None or payload.latitude is None:
        return False
    return (
        abs(stored["latitude"] - payload.latitude) <= COORDINATE_TOLERANCE
        and abs(stored["longitude"] - payload.longitude) <= COORDINATE_TOLERANCE
    )


def location_meta_for_write(payload, stored=None) -> dict:
    """GEO-M1.1: coordinate provenance to write, distinguishing omitted from explicit.

    A client that sends any location field (the GEO-M1 Agent CRM) states the
    provenance explicitly, explicit nulls included, and it is stored as validated.
    A client that omits all of them (Agent CRM APKs built before GEO-M1) must not
    erase anything it does not know about:
      - coordinates unchanged: keep the stored provenance exactly;
      - coordinates changed or newly entered: they were typed, so 'manual' with
        no GPS accuracy or capture time;
      - coordinates cleared: no provenance.
    """
    if set(LOCATION_META_FIELDS) & payload.model_fields_set:
        return {name: getattr(payload, name) for name in LOCATION_META_FIELDS}
    if payload.latitude is None:
        return dict.fromkeys(LOCATION_META_FIELDS)
    if stored is not None and same_coordinates(stored, payload):
        return {name: stored[name] for name in LOCATION_META_FIELDS}
    return {"location_source": "manual", "location_accuracy_m": None, "location_captured_at": None}


def field_values(payload, meta: dict) -> tuple:
    """Values for COLUMN_FIELDS, in order. ``meta`` overrides payload values by field name."""
    return tuple(meta[name] if name in meta else getattr(payload, name)
                 for name in ("builder_id" if field == "builder_name" else field for field in PUBLIC_FIELDS))


BUILDER_KEY = re.compile(r"[^a-z0-9ఀ-౿]")
RERA_ADMIN_ONLY = ("Only an admin can mark a RERA number as verified from documents. "
                   "Save it as owner reported; an admin verifies it before approval.")


def builder_key(name: str) -> str:
    """Same normalization as the builders.name_key generated column."""
    return BUILDER_KEY.sub("", name.lower())


def resolve_builder(cursor, name: str | None, user) -> UUID | None:
    """The shared builder record for ``name`` (case, spacing and punctuation insensitive), created
    once if new. Safe under concurrent saves: the unique name_key decides, and a lost race re-reads."""
    if name is None:
        return None
    name = " ".join(name.split())
    if not builder_key(name):
        raise HTTPException(status_code=422, detail="Enter a builder name that contains letters or numbers.")
    cursor.execute(
        """INSERT INTO public.builders (id, name, created_by) VALUES (%s, %s, %s)
           ON CONFLICT (name_key) DO NOTHING RETURNING id;""",
        (uuid4(), name, user["id"]),
    )
    row = cursor.fetchone()
    if row is None:
        cursor.execute("SELECT id FROM public.builders WHERE name_key = %s;", (builder_key(name),))
        row = cursor.fetchone()
    return row["id"]


def project_fact_values(payload, stored, user) -> dict:
    """Migration 014 values to write (by field name, plus builder_id and rera_verified_by).

    - Omitted entirely (Agent CRM APKs built before 014): keep what is stored.
    - RERA "document_checked" can only be set by an admin. An agent may re-save an already verified
      number unchanged; changing the number drops the verification.
    """
    if stored is not None and not set(PROJECT_FACT_FIELDS) & payload.model_fields_set:
        kept = {name: stored[name] for name in PROJECT_FACT_FIELDS if name != "builder_name"}
        return {**kept, "builder_id": stored["builder_id"], "rera_verified_by": stored["rera_verified_by"]}
    values = {name: getattr(payload, name) for name in PROJECT_FACT_FIELDS if name != "builder_name"}
    values["builder_id"] = None  # resolved by the caller inside its transaction
    verified_before = (stored is not None and stored["rera_source"] == "document_checked"
                       and stored["rera_number"] == payload.rera_number)
    values["rera_verified_by"] = None
    if payload.rera_source == "document_checked":
        if verified_before:
            values["rera_verified_by"] = stored["rera_verified_by"]
            values["rera_checked_on"] = payload.rera_checked_on or stored["rera_checked_on"]
        elif user["role"] == "admin":
            values["rera_verified_by"] = user["id"]
            values["rera_checked_on"] = payload.rera_checked_on or date.today()
        else:
            raise HTTPException(status_code=403, detail=RERA_ADMIN_ONLY)
    return values


@router.post("", status_code=201, response_model=PropertySummary)
def create_property(
    payload: PropertyDraft, response: Response, user=Depends(require_staff)
):
    response.headers["Cache-Control"] = "no-store"
    meta = location_meta_for_write(payload)
    facts = project_fact_values(payload, None, user)
    with get_connection() as connection:
        with connection.cursor() as cursor:
            facts["builder_id"] = resolve_builder(cursor, payload.builder_name, user)
            meta = {**meta, **facts}
            names = ("created_by", *COLUMN_FIELDS, "rera_verified_by")
            cursor.execute(
                sql.SQL(
                    "INSERT INTO public.properties ({}) VALUES ({}) RETURNING {};"
                ).format(
                    columns(names),
                    sql.SQL(", ").join(sql.Placeholder() for _ in names),
                    columns(SUMMARY_FIELDS),
                ),
                (user["id"], *field_values(payload, meta), meta["rera_verified_by"]),
            )
            record = cursor.fetchone()
            save_private_details(cursor, record["id"], payload)
    return record


@router.get("", response_model=list[PropertySummary])
def list_properties(response: Response, user=Depends(require_staff)):
    response.headers["Cache-Control"] = "no-store"
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                sql.SQL("""SELECT {}, {} FROM public.properties AS p
                    WHERE p.created_by = %s OR %s = 'admin'
                    ORDER BY p.created_at DESC, p.id DESC LIMIT 100;""").format(
                    columns(SUMMARY_FIELDS, "p"), CORRECTION_REASON
                ),
                (user["id"], user["role"]),
            )
            return cursor.fetchall()


@router.get("/{property_id}", response_model=PropertyDetails)
def get_property(property_id: UUID, response: Response, user=Depends(require_staff)):
    response.headers["Cache-Control"] = "no-store"
    with get_connection() as connection:
        with connection.cursor() as cursor:
            return read_details(cursor, property_id, user)


@router.put("/{property_id}", response_model=PropertyDetails)
def update_property(
    property_id: UUID,
    payload: PropertyUpdate,
    response: Response,
    user=Depends(require_staff),
):
    response.headers["Cache-Control"] = "no-store"
    with get_connection() as connection:
        with connection.cursor() as cursor:
            # The row lock serializes concurrent saves; provenance is decided against
            # the locked, current row (GEO-M1.1).
            cursor.execute(
                sql.SQL("""SELECT status, version, latitude, longitude, location_source,
                          location_accuracy_m, location_captured_at, builder_id, rera_verified_by, {}
                   FROM public.properties
                   WHERE id = %s AND (created_by = %s OR %s = 'admin')
                   FOR UPDATE;""").format(
                    columns([name for name in PROJECT_FACT_FIELDS if name != "builder_name"])),
                (property_id, user["id"], user["role"]),
            )
            existing = cursor.fetchone()
            if existing is None:
                raise HTTPException(status_code=404, detail="Property not found.")
            if existing["status"] != "draft":
                raise HTTPException(
                    status_code=409, detail="Only draft properties can be edited."
                )
            if existing["version"] != payload.version:
                raise HTTPException(
                    status_code=409,
                    detail="This draft changed since you opened it. Reopen it to load the latest version before saving.",
                )
            facts = project_fact_values(payload, existing, user)
            if set(PROJECT_FACT_FIELDS) & payload.model_fields_set:
                facts["builder_id"] = resolve_builder(cursor, payload.builder_name, user)
            meta = {**location_meta_for_write(payload, existing), **facts}
            cursor.execute(
                sql.SQL("""UPDATE public.properties SET {}, rera_verified_by = %s,
                    version = version + 1, updated_at = clock_timestamp()
                    WHERE id = %s;""").format(
                    sql.SQL(", ").join(
                        sql.SQL("{} = %s").format(sql.Identifier(name))
                        for name in COLUMN_FIELDS
                    )
                ),
                (*field_values(payload, meta), meta["rera_verified_by"], property_id),
            )
            save_private_details(cursor, property_id, payload)
            return read_details(cursor, property_id, user)


class ListingTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)


def transition_property(property_id, version, user, *, publish: bool):
    expected = "submitted" if publish else "draft"
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT id FROM public.properties
                   WHERE id = %s AND (created_by = %s OR %s = 'admin')
                   FOR UPDATE;""",
                (property_id, user["id"], user["role"]),
            )
            if cursor.fetchone() is None:
                raise HTTPException(status_code=404, detail="Property not found.")
            record = read_details(cursor, property_id, user)
            if record["status"] != expected or record["version"] != version:
                raise HTTPException(
                    status_code=409,
                    detail="This listing changed. Refresh it and review the current version.",
                )

            missing = [
                label
                for field, label in (
                    ("title", "title"), ("locality", "locality"), ("city", "city"),
                )
                if not (record[field] or "").strip()
            ]
            for field, label in (("price", "price"), ("area_sqft", "area")):
                if record[field] is None:
                    missing.append(label)
            if record["property_type"] != "plot" and record["bedrooms"] is None:
                missing.append("bedroom count")
            if not record["listing_consent"]:
                missing.append("owner consent to publish")
            if record["availability"] != "available":
                missing.append("available status")
            if missing:
                raise HTTPException(
                    status_code=422,
                    detail=f"Complete these items first: {', '.join(missing)}.",
                )

            if publish:
                cursor.execute(
                    """UPDATE public.properties
                       SET status = 'approved', reviewed_by = %s, reviewed_at = CURRENT_TIMESTAMP,
                           updated_at = CURRENT_TIMESTAMP, version = version + 1
                       WHERE id = %s;""",
                    (user["id"], property_id),
                )
                # Digital Studio: savepoint-protected, never blocks approval.
                enqueue_on_publish(connection, property_id, user["id"])
            else:
                cursor.execute(
                    """UPDATE public.properties
                       SET status = 'submitted', submitted_at = CURRENT_TIMESTAMP,
                           updated_at = CURRENT_TIMESTAMP, version = version + 1
                       WHERE id = %s;""",
                    (property_id,),
                )
            return read_details(cursor, property_id, user)


@router.post("/{property_id}/submit", response_model=PropertySummary)
def submit_property(
    property_id: UUID, payload: ListingTransition, response: Response,
    user=Depends(require_staff),
):
    response.headers["Cache-Control"] = "no-store"
    return transition_property(property_id, payload.version, user, publish=False)


@router.post("/{property_id}/approve", response_model=PropertySummary)
def approve_property(
    property_id: UUID, payload: ListingTransition, response: Response,
    user=Depends(require_admin),
):
    response.headers["Cache-Control"] = "no-store"
    return transition_property(property_id, payload.version, user, publish=True)


class ReturnListing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1, le=2147483647)
    reason: str = Field(min_length=3, max_length=500)


def return_property(property_id, version, reason, user):
    """Submitted -> draft for corrections, in one transaction with its audit event.

    The listing stays with the agent who created it, who sees the reason, edits
    and submits again. Facts, media and private details are kept. A repeated
    request for the same version returns the draft instead of failing."""
    reason = " ".join(reason.split())
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail="Tell the agent what to correct.")
    with get_connection() as connection, connection.cursor() as cursor:
        row = cursor.execute(
            "SELECT status, version FROM public.properties WHERE id = %s FOR UPDATE;", (property_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Property not found.")
        if row["status"] == "draft":
            replay = cursor.execute(
                """SELECT to_version FROM public.property_lifecycle_events
                   WHERE property_id = %s AND action = 'returned' AND from_version = %s;""",
                (property_id, version),
            ).fetchone()
            if replay is not None and replay["to_version"] == row["version"]:
                return read_details(cursor, property_id, user)  # same request again, nothing changed since
        if row["status"] != "submitted":
            raise HTTPException(status_code=409, detail="Only submitted listings can be returned to draft.")
        if row["version"] != version:
            raise HTTPException(status_code=409,
                                detail="This listing changed. Refresh it and review the current version.")
        new_version = cursor.execute(
            """UPDATE public.properties SET status = 'draft', version = version + 1,
                   updated_at = clock_timestamp()
               WHERE id = %s RETURNING version;""", (property_id,),
        ).fetchone()["version"]
        cursor.execute(
            """INSERT INTO public.property_lifecycle_events
                   (id, property_id, action, from_status, to_status, from_version, to_version, actor_id, reason)
               VALUES (%s, %s, 'returned', 'submitted', 'draft', %s, %s, %s, %s);""",
            (uuid4(), property_id, version, new_version, user["id"], reason),
        )
        return read_details(cursor, property_id, user)


@router.post("/{property_id}/return-to-draft", response_model=PropertyDetails)
def return_listing(
    property_id: UUID, payload: ReturnListing, response: Response, user=Depends(require_admin),
):
    response.headers["Cache-Control"] = "no-store"
    return return_property(property_id, payload.version, payload.reason, user)


class ReopenListing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1, le=2147483647)
    reason: str = Field(min_length=3, max_length=500)


# Marketing jobs that still describe the reopened version. A job a render worker
# is processing cannot be cancelled here; the worker's commit re-check rejects it.
STALE_MARKETING = ("queued", "awaiting_review", "approved")


def reopen_property(property_id, version, reason, user):
    """Approved -> draft for edits, in one transaction with its audit event.

    Keeps the id, owner, builder, facts, private details, media, walkthrough,
    panoramas and enquiries. Public endpoints only serve approved listings, so
    the listing leaves customer search, AI answers, the app and the website
    until it is approved again. A repeated request for the same version returns
    the reopened draft instead of failing."""
    reason = " ".join(reason.split())
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail="Give a reason for reopening this listing.")
    with get_connection() as connection, connection.cursor() as cursor:
        row = cursor.execute(
            "SELECT status, version FROM public.properties WHERE id = %s FOR UPDATE;", (property_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Property not found.")
        if row["status"] == "draft":
            replay = cursor.execute(
                """SELECT to_version FROM public.property_lifecycle_events
                   WHERE property_id = %s AND action = 'reopened' AND from_version = %s;""",
                (property_id, version),
            ).fetchone()
            if replay is not None and replay["to_version"] == row["version"]:
                return read_details(cursor, property_id, user)  # same request again, nothing changed since
        if row["status"] != "approved":
            raise HTTPException(status_code=409, detail="Only approved listings can be reopened for edits.")
        if row["version"] != version:
            raise HTTPException(status_code=409,
                                detail="This listing changed. Refresh it and review the current version.")
        new_version = cursor.execute(
            """UPDATE public.properties SET status = 'draft', version = version + 1,
                   updated_at = clock_timestamp()
               WHERE id = %s RETURNING version;""", (property_id,),
        ).fetchone()["version"]
        cursor.execute(
            """INSERT INTO public.property_lifecycle_events
                   (id, property_id, action, from_status, to_status, from_version, to_version, actor_id, reason)
               VALUES (%s, %s, 'reopened', 'approved', 'draft', %s, %s, %s, %s);""",
            (uuid4(), property_id, version, new_version, user["id"], reason),
        )
        jobs = cursor.execute(
            """SELECT id FROM public.marketing_jobs WHERE property_id = %s AND status = ANY(%s)
               ORDER BY created_at, id;""", (property_id, list(STALE_MARKETING)),
        ).fetchall()
        for job in jobs:
            marketing_transition(cursor, job["id"], "cancelled", actor_id=user["id"],
                                 reason="Listing reopened for edits")
        return read_details(cursor, property_id, user)


@router.post("/{property_id}/reopen", response_model=PropertyDetails)
def reopen_listing(
    property_id: UUID, payload: ReopenListing, response: Response, user=Depends(require_admin),
):
    response.headers["Cache-Control"] = "no-store"
    return reopen_property(property_id, payload.version, payload.reason, user)


class AvailabilityChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1, le=2147483647)
    availability: Literal["available", "sold", "withdrawn"]
    reason: str = Field(min_length=3, max_length=500)


def change_availability(property_id, version, target, reason, user):
    """Admin: mark one listing (one sellable unit) available, sold or withdrawn.

    Allowed on approved listings and drafts, not while a listing awaits review.
    Under the row lock: version + 1 and an audit row (migration 018). Sold or
    withdrawn approved listings leave every public surface at once (public
    queries require availability = 'available') and their pending marketing
    jobs are cancelled; relisting an approved listing creates a fresh job for
    the new version. Facts, media and enquiries are untouched. A repeated
    request for the same version returns the listing instead of failing."""
    reason = " ".join(reason.split())
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail="Give a reason for this availability change.")
    with get_connection() as connection, connection.cursor() as cursor:
        row = cursor.execute(
            "SELECT status, version, availability FROM public.properties WHERE id = %s FOR UPDATE;",
            (property_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Property not found.")
        if row["availability"] == target:
            replay = cursor.execute(
                """SELECT to_version FROM public.property_lifecycle_events
                   WHERE property_id = %s AND action = 'availability_changed'
                     AND from_version = %s AND to_availability = %s;""",
                (property_id, version, target),
            ).fetchone()
            if replay is not None and replay["to_version"] == row["version"]:
                return read_details(cursor, property_id, user)  # same request again
            raise HTTPException(status_code=409, detail=f"This listing is already marked {target}.")
        if row["status"] not in ("approved", "draft"):
            raise HTTPException(
                status_code=409,
                detail="Availability can change on approved listings and drafts, not while a listing awaits review.",
            )
        if row["version"] != version:
            raise HTTPException(status_code=409,
                                detail="This listing changed. Refresh it and review the current version.")
        new_version = cursor.execute(
            """UPDATE public.properties SET availability = %s, version = version + 1,
                   updated_at = clock_timestamp()
               WHERE id = %s RETURNING version;""", (target, property_id),
        ).fetchone()["version"]
        cursor.execute(
            """INSERT INTO public.property_lifecycle_events
                   (id, property_id, action, from_status, to_status, from_version, to_version, actor_id,
                    reason, from_availability, to_availability)
               VALUES (%s, %s, 'availability_changed', %s, %s, %s, %s, %s, %s, %s, %s);""",
            (uuid4(), property_id, row["status"], row["status"], version, new_version, user["id"], reason,
             row["availability"], target),
        )
        if row["status"] == "approved" and target != "available":
            jobs = cursor.execute(
                """SELECT id FROM public.marketing_jobs WHERE property_id = %s AND status = ANY(%s)
                   ORDER BY created_at, id;""", (property_id, list(STALE_MARKETING)),
            ).fetchall()
            for job in jobs:
                marketing_transition(cursor, job["id"], "cancelled", actor_id=user["id"],
                                     reason=f"Listing marked {target}")
        elif row["status"] == "approved":
            enqueue_relisted(connection, property_id, user["id"])
        return read_details(cursor, property_id, user)


def enqueue_relisted(connection, property_id, actor_id):
    """Fresh marketing job for a relisted approved listing. Never blocks the change."""
    if not marketing_jobs.enabled():
        return
    try:
        with connection.transaction(), connection.cursor() as cursor:  # savepoint
            marketing_jobs.enqueue(cursor, property_id, actor_id, "Listing relisted as available")
    except Exception as error:  # noqa: BLE001 - reconcile backfills a missed job
        marketing_jobs.log.warning("Marketing job not created for relisted property %s (%s); reconcile will retry.",
                                   property_id, type(error).__name__)


@router.post("/{property_id}/availability", response_model=PropertyDetails)
def update_availability(
    property_id: UUID, payload: AvailabilityChange, response: Response, user=Depends(require_admin),
):
    response.headers["Cache-Control"] = "no-store"
    return change_availability(property_id, payload.version, payload.availability, payload.reason, user)


class ReraVerification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    verified: bool


@router.post("/{property_id}/rera-verification", response_model=PropertyDetails)
def verify_rera(
    property_id: UUID, payload: ReraVerification, response: Response, user=Depends(require_admin),
):
    """Admin only: mark the recorded RERA number as checked against documents (or withdraw it).
    Works on drafts and submitted listings so it can happen during review; approved listings stay
    as approved."""
    response.headers["Cache-Control"] = "no-store"
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT status, version, rera_number FROM public.properties WHERE id = %s FOR UPDATE;",
                (property_id,),
            )
            row = cursor.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Property not found.")
            if row["status"] not in ("draft", "submitted") or row["version"] != payload.version:
                raise HTTPException(status_code=409,
                                    detail="This listing changed. Refresh it and review the current version.")
            if row["rera_number"] is None:
                raise HTTPException(status_code=422, detail="This listing has no RERA number to verify.")
            cursor.execute(
                """UPDATE public.properties
                   SET rera_source = %s, rera_checked_on = CURRENT_DATE, rera_verified_by = %s,
                       version = version + 1, updated_at = clock_timestamp()
                   WHERE id = %s;""",
                ("document_checked" if payload.verified else "owner_reported",
                 user["id"] if payload.verified else None, property_id),
            )
            return read_details(cursor, property_id, user)


class BuilderIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)


@builders_router.get("")
def list_builders(response: Response, user=Depends(require_staff)):
    """Builder names for the Agent CRM picker (no creator or internal details)."""
    response.headers["Cache-Control"] = "no-store"
    with get_connection() as connection:
        connection.autocommit = True
        rows = connection.execute("SELECT id, name FROM public.builders ORDER BY name LIMIT 500;").fetchall()
    return {"builders": rows}


@builders_router.post("")
def create_builder(payload: BuilderIn, response: Response, user=Depends(require_staff)):
    """Returns the existing builder when the normalized name already exists (no duplicates)."""
    response.headers["Cache-Control"] = "no-store"
    with get_connection() as connection, connection.cursor() as cursor:
        builder_id = resolve_builder(cursor, payload.name, user)
        cursor.execute("SELECT id, name FROM public.builders WHERE id = %s;", (builder_id,))
        return cursor.fetchone()
