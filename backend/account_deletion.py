"""Password-confirmed customer erasure shared by the app and the public web page."""

import hashlib
import hmac
from threading import BoundedSemaphore

from fastapi import APIRouter, HTTPException, Request, Response
from psycopg import Error
from pydantic import Field, UUID4, ValidationError
from starlette.concurrency import run_in_threadpool

from auth import COOKIE_NAME, COOKIE_SECURE, DUMMY_HASH, JWT_SECRET, LoginRequest, check_origin, password_hasher
from database import get_connection
from deletion_ledger import LedgerError, advance, configured_ledger, local_checkpoint, required
from rate_limits import consume


router = APIRouter(prefix="/auth", tags=["Authentication"])
verification_slots = BoundedSemaphore(2)


class DeletionRequest(LoginRequest):
    request_id: UUID4
    confirmed: bool = Field(strict=True)


def receipt_exists(receipt):
    with get_connection() as connection:
        return connection.execute(
            """SELECT 1 FROM public.customer_deletion_audit
               WHERE receipt_hash = %s AND completed_at > CURRENT_TIMESTAMP - INTERVAL '24 hours'""",
            (receipt,),
        ).fetchone() is not None


def delete_verified_customer(body, address):
    email = str(body.email).lower()
    receipt = hmac.new(
        JWT_SECRET.encode(), f"customer-delete:{body.request_id}:{email}".encode(), hashlib.sha256
    ).hexdigest()
    try:
        if receipt_exists(receipt):
            return
        consume("delete-source", address, 12, 60,
                ("delete-account", email, 5, 900), ("delete-global", "all", 24, 60))
        with get_connection() as connection:
            account = connection.execute(
                """SELECT id, password_hash, role FROM public.users
                   WHERE email = %s AND account_deleted_at IS NULL""", (email,)
            ).fetchone()

        # Argon2 runs outside a database transaction and uses the dummy hash
        # for unknown addresses to avoid making this an account lookup.
        if not verification_slots.acquire(blocking=False):
            raise HTTPException(503, "Deletion is busy. Try again.", headers={"Retry-After": "2"})
        try:
            password_ok = password_hasher.verify(body.password, account["password_hash"] if account else DUMMY_HASH)
        finally:
            verification_slots.release()
        if account and password_ok and account["role"] == "customer":
            with get_connection() as connection:
                checkpoint = local_checkpoint(connection) if required() else None
                completed = connection.execute(
                    "SELECT public.erase_customer_account(%s, %s, %s) AS completed",
                    (account["id"], account["password_hash"], receipt),
                ).fetchone()["completed"]
                if completed and checkpoint is not None:
                    # The SQL changes and checkpoint are still uncommitted. An off-site failure
                    # rolls them back. A crash after the off-site commit leaves a recoverable intent.
                    event = configured_ledger().record(checkpoint, account["id"], receipt)
                    advance(connection, event)
            if completed:
                return

        if receipt_exists(receipt):
            return
        raise HTTPException(401, "Could not verify this customer account. Check your email and password.")
    except (Error, LedgerError):
        # A database error can include bound values in its diagnostics. The
        # response and application logs must never include those details.
        raise HTTPException(503, "Deletion is temporarily unavailable. Try again.") from None


@router.post("/account-deletion", status_code=204)
async def request_account_deletion(request: Request):
    check_origin(request)
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Use application/json.")

    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 4096:
            raise HTTPException(413, "Deletion request is too large.")
        raw.extend(chunk)
    try:
        body = DeletionRequest.model_validate_json(raw)
    except ValidationError:
        raise HTTPException(400, "Check the account details and confirm deletion.") from None
    if not body.confirmed:
        raise HTTPException(400, "Confirm account deletion before continuing.")

    try:
        await run_in_threadpool(delete_verified_customer, body, request.client.host if request.client else "unknown")
    except HTTPException as error:
        error.headers = {**(error.headers or {}), "Cache-Control": "no-store"}
        raise
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(COOKIE_NAME, path="/auth", httponly=True, secure=COOKIE_SECURE,
                           samesite="none" if COOKIE_SECURE else "lax")
    return response
