"""Read-only Owner OS summary: GET /internal/owner-os/v1/summary.

Owner OS (the owner's monitoring console) polls this endpoint for four aggregate counts. It mirrors
the Leela's Kitchen Owner OS integration (contract v1) and is documented in
docs/owner-os-integration.md.

Safety properties:
- Aggregates only. The response holds counts, statuses and a date: never a property, an enquiry, a
  customer name, phone number, email or any row identifier.
- Dedicated service credential. ``OWNER_OS_TOKEN_SHA256`` stores SHA-256 hashes, never tokens. The
  presented token is hashed and compared with every configured hash in constant time, without early
  exit. Up to two entries are accepted so a token can be rotated without downtime. Staff and customer
  JWTs are not accepted here, and the service token is not a JWT, so it works on no other route.
- Fails closed: missing or malformed configuration returns 503 and authenticates nobody.
- HTTPS only, except for a loopback client calling a loopback host (local development).
- 60 requests per minute per token through the shared database limiter, which itself fails closed.
- One short READ ONLY transaction with a 2 second statement timeout. If the enquiry count fails, that
  block is omitted and health becomes degraded; nothing is defaulted to zero.
- ``Cache-Control: no-store``. Request logs carry the token id, status and latency only.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from psycopg import Error, errors

from database import PoolTimeout, get_connection
from rate_limits import LimitReached, consume

CONTRACT_VERSION = "1.0"
BUSINESS_TIMEZONE = "Asia/Kolkata"
MAX_ACTIVE_TOKENS = 2
RATE_LIMIT = (60, 60)  # requests, seconds, per token
STATEMENT_TIMEOUT = "2s"
DATA_ENVIRONMENTS = ("synthetic", "staging", "production")

_HASH = re.compile(r"^[a-f0-9]{64}$")
_TOKEN_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
# Service tokens are >= 32 random characters; the upper bound stops oversized headers being hashed.
_BEARER = re.compile(r"^Bearer ([A-Za-z0-9._~+/=-]{32,512})$")
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}

router = APIRouter(include_in_schema=False)

logger = logging.getLogger("leia.owner_os")
if not logger.handlers:
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


# ------------------------------------------------------------------ configuration


@dataclass(frozen=True)
class OwnerOsConfig:
    ok: bool
    reason: str = ""
    tokens: tuple[tuple[str, bytes], ...] = ()
    data_environment: str | None = None


def read_config(env=None) -> OwnerOsConfig:
    """Parse OWNER_OS_TOKEN_SHA256 ("id:hash,id:hash") and OWNER_OS_DATA_ENVIRONMENT.

    Any problem yields ok=False. Reasons name the setting, never its value."""
    env = os.environ if env is None else env
    raw = str(env.get("OWNER_OS_TOKEN_SHA256", "")).strip()
    if not raw:
        return OwnerOsConfig(False, "OWNER_OS_TOKEN_SHA256 is not set")
    entries = [part.strip() for part in raw.split(",") if part.strip()]
    if not entries:
        return OwnerOsConfig(False, "OWNER_OS_TOKEN_SHA256 is empty")
    if len(entries) > MAX_ACTIVE_TOKENS:
        return OwnerOsConfig(False, f"OWNER_OS_TOKEN_SHA256 accepts at most {MAX_ACTIVE_TOKENS} hashes")
    tokens: list[tuple[str, bytes]] = []
    for index, entry in enumerate(entries, start=1):
        token_id, sep, digest = entry.rpartition(":")
        if not sep:
            token_id, digest = f"token{index}", entry
        digest = digest.lower()
        if not _TOKEN_ID.fullmatch(token_id):
            return OwnerOsConfig(False, f"token id #{index} is invalid")
        if not _HASH.fullmatch(digest):
            return OwnerOsConfig(False, f"token hash #{index} is not 64 hex characters")
        value = bytes.fromhex(digest)
        if any(existing_id == token_id for existing_id, _ in tokens):
            return OwnerOsConfig(False, "token ids must be unique")
        if any(existing == value for _, existing in tokens):
            return OwnerOsConfig(False, "token hashes must be unique")
        tokens.append((token_id, value))
    environment = str(env.get("OWNER_OS_DATA_ENVIRONMENT", "")).strip().lower() or None
    if environment is not None and environment not in DATA_ENVIRONMENTS:
        return OwnerOsConfig(False, "OWNER_OS_DATA_ENVIRONMENT must be one of " + ", ".join(DATA_ENVIRONMENTS))
    return OwnerOsConfig(True, tokens=tuple(tokens), data_environment=environment)


def match_token(presented: str, tokens) -> str | None:
    """The id of the configured token whose hash matches, or None. Every hash is compared."""
    digest = hashlib.sha256(presented.encode("utf-8")).digest()
    matched = None
    for token_id, expected in tokens:
        if hmac.compare_digest(digest, expected) and matched is None:
            matched = token_id
    return matched


def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    if host in _LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _is_https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if request.url.scheme == "https" or forwarded == "https":
        return True
    # Plain HTTP only when both ends are this machine (local development and tests).
    client = request.client.host if request.client else None
    return _is_loopback(client) and _is_loopback(request.url.hostname)


# ------------------------------------------------------------------ data


class SummaryUnavailable(Exception):
    """The property counts could not be read; the endpoint answers 503."""


SUMMARY_SQL = """
    SELECT now() AS generated_at,
           (now() AT TIME ZONE %(tz)s)::date AS business_date,
           count(*) AS total,
           count(*) FILTER (WHERE status = 'approved') AS approved,
           count(*) FILTER (WHERE status = 'approved' AND availability = 'available') AS approved_available
    FROM public.properties
"""
# Half-open range for the business day in Asia/Kolkata, compared against timestamptz so the existing
# column type is used as is. No index covers created_at alone (see docs/owner-os-integration.md).
ENQUIRIES_SQL = """
    SELECT count(*) AS today_total
    FROM public.property_enquiries
    WHERE created_at >= (%(day)s::date)::timestamp AT TIME ZONE %(tz)s
      AND created_at < ((%(day)s::date) + 1)::timestamp AT TIME ZONE %(tz)s
"""


def _generated_at(props) -> datetime:
    value = props.get("generated_at") if hasattr(props, "get") else None
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def read_summary() -> dict:
    """Counts from one short read-only transaction. Raises SummaryUnavailable if properties fail."""
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'")
                cursor.execute(SUMMARY_SQL, {"tz": BUSINESS_TIMEZONE})
                props = cursor.fetchone()
                enquiries = None
                try:
                    with connection.transaction():  # savepoint: a failure here leaves the counts above
                        cursor.execute(ENQUIRIES_SQL, {"tz": BUSINESS_TIMEZONE, "day": props["business_date"]})
                        enquiries = cursor.fetchone()["today_total"]
                except Error as error:
                    logger.warning(json.dumps({"event": "owner_os.enquiries_unavailable",
                                               "error": type(error).__name__}))
    except (Error, OSError, PoolTimeout) as error:
        logger.warning(json.dumps({"event": "owner_os.summary_unavailable", "error": type(error).__name__,
                                   "timeout": isinstance(error, errors.QueryCanceled)}))
        raise SummaryUnavailable from None

    summary = {
        "contract_version": CONTRACT_VERSION,
        "system_id": "leia",
        # The same instant as business_date (now() is fixed for the transaction), so the two can never
        # straddle midnight; Owner OS v1.0 rejects a business_date that is not generated_at's local day.
        "generated_at": _generated_at(props).isoformat().replace("+00:00", "Z"),
        "business_date": props["business_date"].isoformat(),
        "timezone": BUSINESS_TIMEZONE,
        "health": {"status": "healthy" if enquiries is not None else "degraded",
                   "components": {"database": "healthy" if enquiries is not None else "degraded"}},
        "properties": {"total": int(props["total"]), "approved": int(props["approved"]),
                       "approved_available": int(props["approved_available"])},
    }
    if enquiries is not None:
        summary["enquiries"] = {"today_total": int(enquiries)}
    return summary


# ------------------------------------------------------------------ route


def _error(status: int, code: str, message: str, **headers) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status,
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", **headers})


@router.get("/internal/owner-os/v1/summary")
async def owner_os_summary(request: Request):
    started = time.perf_counter()
    token_id = None
    response = None
    try:
        config = read_config()
        if not config.ok:
            response = _error(503, "internal_error", "Owner OS integration is not configured")
            return response
        if not _is_https(request):
            response = _error(403, "forbidden", "HTTPS is required")
            return response
        match = _BEARER.fullmatch(request.headers.get("authorization", ""))
        token_id = match_token(match.group(1), config.tokens) if match else None
        if token_id is None:
            response = _error(401, "unauthorized", "Missing or invalid service credentials",
                              **{"WWW-Authenticate": 'Bearer realm="owner-os"'})
            return response
        try:
            await run_in_threadpool(consume, "owner_os_summary", token_id, *RATE_LIMIT)
        except LimitReached as limit:
            response = _error(429, "rate_limited", "Too many requests", **(limit.headers or {}))
            return response
        except Exception:  # the limiter fails closed (503) when its store is unavailable
            response = _error(503, "internal_error", "Summary is temporarily unavailable", **{"Retry-After": "5"})
            return response
        try:
            summary = await run_in_threadpool(read_summary)
        except SummaryUnavailable:
            response = _error(503, "internal_error", "Summary is temporarily unavailable", **{"Retry-After": "5"})
            return response
        if config.data_environment:
            summary["data_environment"] = config.data_environment
        response = JSONResponse(summary, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
        return response
    finally:
        try:
            logger.info(json.dumps({
                "event": "owner_os.request", "method": request.method, "path": request.url.path,
                "status": response.status_code if response is not None else 500,
                "latency_ms": round((time.perf_counter() - started) * 1000, 1), "token_id": token_id}))
        except Exception:  # logging must never break a response
            pass
