"""Public consultation intake and property-scoped staff access."""

import hashlib
import hmac
import os
import re
import time
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from psycopg import Error
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictBool, StringConstraints, ValidationError, field_validator

from auth import require_staff
from database import get_connection
from rate_limits import consume

router = APIRouter(tags=["Property enquiries"])
NO_STORE = {"Cache-Control": "no-store"}
MAX_BODY_BYTES = 8192
PAGE_SIZE = 50


class ConsultationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    request_id: UUID
    customer_name: Annotated[str, StringConstraints(min_length=2, max_length=100)]
    phone: Annotated[str, StringConstraints(max_length=30)]
    email: EmailStr | None = Field(default=None, max_length=254)
    preferred_contact_time: Annotated[str, StringConstraints(max_length=100)] | None = None
    message: Annotated[str, StringConstraints(max_length=500)] | None = None
    consent: StrictBool
    website: Literal[""] = ""

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, value: str) -> str:
        if not re.fullmatch(r"\+?[0-9()\s-]+", value):
            raise ValueError("Invalid phone")
        phone = re.sub(r"[()\s-]", "", value)
        if re.fullmatch(r"[6-9][0-9]{9}", phone):
            phone = "+91" + phone
        if not re.fullmatch(r"\+[1-9][0-9]{7,14}", phone):
            raise ValueError("Invalid phone")
        if phone.startswith("+91") and not re.fullmatch(r"\+91[1-9][0-9]{9}", phone):
            raise ValueError("Invalid Indian phone")
        return phone

    @field_validator("consent")
    @classmethod
    def require_consent(cls, value: bool) -> bool:
        if not value:
            raise ValueError("Consent is required")
        return value


class StaffEnquiry(BaseModel):
    id: UUID
    customer_name: str
    phone: str
    email: str | None
    preferred_contact_time: str | None
    message: str | None
    consented_at: datetime
    created_at: datetime


class StaffEnquiryPage(BaseModel):
    enquiries: list[StaffEnquiry]
    next_offset: int | None


PUBLIC_FIELD_ERRORS = frozenset({
    "customer_name", "phone", "email", "preferred_contact_time", "message", "consent",
})


def fail(status: int, detail, **headers):
    return HTTPException(status, detail, headers={**NO_STORE, **headers})


def check_quota(bucket: str, identity: str, count: int, seconds: int):
    try:
        consume(bucket, identity, count, seconds)
    except HTTPException as error:
        raise fail(error.status_code, error.detail, **(error.headers or {})) from None


RELAY_PATTERN = re.compile(r"v1\.([0-9]{10})\.([0-9a-f]{64})\.([0-9a-f]{64})")


def relay_source(request: Request, property_id: UUID, body: bytearray) -> str:
    secret = os.getenv("LEIA_ENQUIRY_RELAY_SECRET", "").encode()
    if len(secret) < 32:
        raise fail(503, "Enquiries are temporarily unavailable.")

    token = request.headers.get("x-leia-enquiry-relay", "")
    match = RELAY_PATTERN.fullmatch(token)
    if match is not None:
        timestamp, source, signature = match.groups()
        if abs(int(time.time()) - int(timestamp)) <= 120:
            digest = hashlib.sha256(body).hexdigest()
            signed = f"v1.{timestamp}.{source}.{property_id}.{digest}"
            expected = hmac.new(secret, signed.encode(), hashlib.sha256).hexdigest()
            if hmac.compare_digest(signature, expected):
                return source
    raise fail(401, "Enquiry relay verification failed.")


async def read_enquiry_body(request: Request) -> bytearray:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise fail(415, "Send a JSON enquiry.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY_BYTES:
            raise fail(413, "The enquiry is too large.")
        body.extend(chunk)
    return body


def validate_consultation(body: bytearray) -> ConsultationRequest:
    try:
        return ConsultationRequest.model_validate_json(body)
    except ValidationError as error:
        fields = sorted({
            item["loc"][0]
            for item in error.errors(include_input=False, include_context=False, include_url=False)
            if item["loc"] and item["loc"][0] in PUBLIC_FIELD_ERRORS
        })
        raise fail(422, {"fields": fields}) from None


def persist_enquiry(property_id: UUID, enquiry: ConsultationRequest):
    fields = ("customer_name", "phone", "email", "preferred_contact_time", "message")
    contact = {field: getattr(enquiry, field) or None for field in fields}
    try:
        with get_connection() as connection:
            published = connection.execute(
                """SELECT id FROM public.properties
                   WHERE id = %s AND status = 'approved' AND availability = 'available'
                   FOR SHARE""",
                (property_id,),
            ).fetchone()
            if published is None:
                raise fail(404, "Property not found.")

            # Serialize the recent-duplicate check for a property and normalized phone.
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (f"property-enquiry:{property_id}:{enquiry.phone}",),
            )
            previous = connection.execute(
                """SELECT property_id, customer_name, phone, email, preferred_contact_time, message
                   FROM public.property_enquiries WHERE id = %s""",
                (enquiry.request_id,),
            ).fetchone()
            if previous is not None:
                if previous != {"property_id": property_id, **contact}:
                    raise fail(409, "This request cannot be reused. Refresh and try again.")
                return

            recent = connection.execute(
                """SELECT 1 FROM public.property_enquiries
                   WHERE property_id = %s AND phone = %s
                     AND created_at >= CURRENT_TIMESTAMP - INTERVAL '15 minutes' LIMIT 1""",
                (property_id, enquiry.phone),
            ).fetchone()
            if recent is not None:
                return

            inserted = connection.execute(
                """INSERT INTO public.property_enquiries
                       (id, property_id, customer_name, phone, email, preferred_contact_time, message)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (id) DO NOTHING RETURNING id""",
                (enquiry.request_id, property_id, *(contact[field] for field in fields)),
            ).fetchone()
            if inserted is None:
                raise fail(409, "This request cannot be reused. Refresh and try again.")
    except (Error, OSError):
        # Driver errors can include bound data or rejected rows.
        raise fail(503, "Enquiries are temporarily unavailable.", **{"Retry-After": "5"}) from None


@router.post(
    "/properties/{property_id:uuid}/enquiries",
    status_code=204,
    openapi_extra={"parameters": [{"name": "X-LEIA-Enquiry-Relay", "in": "header", "required": True, "schema": {"type": "string"}}], "requestBody": {"required": True, "content": {
        "application/json": {"schema": ConsultationRequest.model_json_schema()},
    }}},
)
async def submit_enquiry(property_id: UUID, request: Request):
    if os.getenv("LEIA_PUBLIC_CONSULTATIONS_ENABLED") != "true":
        raise fail(503, "Enquiries are temporarily unavailable.")
    body = await read_enquiry_body(request)
    source = relay_source(request, property_id, body)
    await run_in_threadpool(check_quota, "enquiry-source", source, 60, 60)
    enquiry = validate_consultation(body)
    await run_in_threadpool(check_quota, "enquiry-phone", enquiry.phone, 6, 900)
    await run_in_threadpool(persist_enquiry, property_id, enquiry)
    return Response(status_code=204, headers=NO_STORE)


@router.get("/staff/properties/{property_id:uuid}/enquiries", response_model=StaffEnquiryPage)
def list_enquiries(
    property_id: UUID,
    response: Response,
    user=Depends(require_staff),
    offset: int = Query(default=0, ge=0),
):
    try:
        with get_connection() as connection:
            rows = connection.execute(
                """
                SELECT e.id, e.customer_name, e.phone, e.email, e.preferred_contact_time,
                       e.message, e.consented_at, e.created_at
                FROM public.properties AS p
                LEFT JOIN LATERAL (
                    SELECT id, customer_name, phone, email, preferred_contact_time,
                           message, consented_at, created_at
                    FROM public.property_enquiries WHERE property_id = p.id
                    ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s
                ) AS e ON true
                WHERE p.id = %s AND (p.created_by = %s OR %s = 'admin')
                ORDER BY e.created_at DESC, e.id DESC
                """,
                (PAGE_SIZE + 1, offset, property_id, user["id"], user["role"]),
            ).fetchall()
    except (Error, OSError):
        raise fail(503, "Enquiries are temporarily unavailable.") from None
    if not rows:
        raise fail(404, "Property not found.")

    response.headers.update(NO_STORE)
    return {
        "enquiries": [row for row in rows[:PAGE_SIZE] if row["id"] is not None],
        "next_offset": offset + PAGE_SIZE if len(rows) > PAGE_SIZE else None,
    }
