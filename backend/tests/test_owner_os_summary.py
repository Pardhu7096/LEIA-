"""Owner OS read-only summary endpoint (GET /internal/owner-os/v1/summary).

Unit tests need no database. Integration tests need an empty disposable local database named
``leia_owner_os_test`` in TEST_DATABASE_URL and only ever write invented (synthetic) rows.
"""

import hashlib
import json
import logging
import os
import secrets
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("JWT_SECRET", "isolated-test-secret-never-use-in-production-12345")
os.environ.setdefault("GROQ_API_KEY", "test-only-not-real")

import auth  # noqa: E402
import migrate_crm  # noqa: E402
import owner_os_summary  # noqa: E402
import rate_limits  # noqa: E402
from auth import create_access_token  # noqa: E402
from owner_os_summary import match_token, read_config  # noqa: E402

PATH = "/internal/owner-os/v1/summary"
ALLOWED_DATABASES = {"leia_owner_os_test"}
TOKEN = secrets.token_urlsafe(32)
NEXT_TOKEN = secrets.token_urlsafe(32)


def sha(token):
    return hashlib.sha256(token.encode()).hexdigest()


def auth_header(token=TOKEN):
    return {"Authorization": f"Bearer {token}"}


FAKE_SUMMARY = {
    "contract_version": "1.0", "system_id": "leia", "generated_at": "2026-12-06T10:00:00Z",
    "business_date": "2026-12-06", "timezone": "Asia/Kolkata",
    "health": {"status": "healthy", "components": {"database": "healthy"}},
    "properties": {"total": 5, "approved": 3, "approved_available": 2}, "enquiries": {"today_total": 1},
}


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("OWNER_OS_TOKEN_SHA256", f"primary:{sha(TOKEN)}")
    monkeypatch.setenv("OWNER_OS_DATA_ENVIRONMENT", "synthetic")


@pytest.fixture
def client(monkeypatch):
    """The real app with the database-backed limiter and summary replaced (no database needed)."""
    import main

    calls = SimpleNamespace(limit=[], summary=0)
    monkeypatch.setattr(owner_os_summary, "consume", lambda *args: calls.limit.append(args))

    def summary():
        calls.summary += 1
        return json.loads(json.dumps(FAKE_SUMMARY))

    monkeypatch.setattr(owner_os_summary, "read_summary", summary)
    http = TestClient(main.app, base_url="https://testserver")
    http.calls = calls
    return http


# ------------------------------------------------------------------ configuration (fails closed)


@pytest.mark.parametrize("raw, reason", [
    ("", "not set"),
    (" , ", "empty"),
    (f"a:{sha('1')},b:{sha('2')},c:{sha('3')}", "at most 2"),
    ("primary:abc", "64 hex"),
    (f"bad id!:{sha('1')}", "token id"),
    (f"a:{sha('1')},a:{sha('2')}", "ids must be unique"),
    (f"a:{sha('1')},b:{sha('1')}", "hashes must be unique"),
])
def test_bad_token_configuration_fails_closed(raw, reason):
    config = read_config({"OWNER_OS_TOKEN_SHA256": raw})
    assert not config.ok and reason in config.reason and sha("1") not in config.reason


def test_configuration_accepts_two_hashes_for_rotation():
    config = read_config({"OWNER_OS_TOKEN_SHA256": f"old:{sha(TOKEN)}, new:{sha(NEXT_TOKEN).upper()}",
                          "OWNER_OS_DATA_ENVIRONMENT": " Synthetic "})
    assert config.ok and [t for t, _ in config.tokens] == ["old", "new"]
    assert config.data_environment == "synthetic"
    assert match_token(NEXT_TOKEN, config.tokens) == "new" and match_token("x" * 40, config.tokens) is None


def test_unknown_data_environment_fails_closed():
    config = read_config({"OWNER_OS_TOKEN_SHA256": sha(TOKEN), "OWNER_OS_DATA_ENVIRONMENT": "prod"})
    assert not config.ok


def test_missing_configuration_returns_503(client, monkeypatch):
    monkeypatch.delenv("OWNER_OS_TOKEN_SHA256", raising=False)
    response = client.get(PATH, headers=auth_header())
    assert response.status_code == 503 and response.headers["cache-control"] == "no-store"
    assert client.calls.summary == 0


def test_invalid_data_environment_returns_503(client, configured, monkeypatch):
    monkeypatch.setenv("OWNER_OS_DATA_ENVIRONMENT", "demo")
    assert client.get(PATH, headers=auth_header()).status_code == 503


# ------------------------------------------------------------------ authentication


@pytest.mark.parametrize("header", [
    None, "", "Bearer", f"Basic {TOKEN}", f"bearer {TOKEN}", f"Bearer {TOKEN[:-1]}x", "Bearer short",
    f"Bearer {TOKEN} extra", f"Bearer {'a' * 600}",
])
def test_authentication_failures_return_401(client, configured, header):
    headers = {} if header is None else {"Authorization": header}
    response = client.get(PATH, headers=headers)
    assert response.status_code == 401
    assert response.json() == {"error": {"code": "unauthorized", "message": "Missing or invalid service credentials"}}
    assert response.headers["www-authenticate"] == 'Bearer realm="owner-os"'
    assert client.calls.summary == 0 and client.calls.limit == []


def test_staff_jwt_is_not_a_service_token(client, configured):
    jwt = create_access_token(uuid4())["access_token"]
    assert client.get(PATH, headers={"Authorization": f"Bearer {jwt}"}).status_code == 401


def test_service_token_does_not_work_on_user_routes(client, configured):
    response = client.get("/auth/me", headers=auth_header())
    assert response.status_code == 401  # not a JWT: rejected before any database access


def test_rotation_old_and_new_tokens_then_revocation(client, monkeypatch):
    monkeypatch.setenv("OWNER_OS_TOKEN_SHA256", f"old:{sha(TOKEN)},new:{sha(NEXT_TOKEN)}")
    assert client.get(PATH, headers=auth_header(TOKEN)).status_code == 200
    assert client.get(PATH, headers=auth_header(NEXT_TOKEN)).status_code == 200
    assert [args[1] for args in client.calls.limit] == ["old", "new"]  # limited per token id
    monkeypatch.setenv("OWNER_OS_TOKEN_SHA256", f"new:{sha(NEXT_TOKEN)}")  # old token revoked
    assert client.get(PATH, headers=auth_header(TOKEN)).status_code == 401
    assert client.get(PATH, headers=auth_header(NEXT_TOKEN)).status_code == 200


def test_success_shape_and_headers(client, configured):
    response = client.get(PATH, headers=auth_header())
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["data_environment"] == "synthetic"
    assert body["properties"] == {"total": 5, "approved": 3, "approved_available": 2}
    assert client.calls.limit == [("owner_os_summary", "primary", 60, 60)]


def test_data_environment_is_omitted_when_not_configured(client, monkeypatch):
    monkeypatch.setenv("OWNER_OS_TOKEN_SHA256", sha(TOKEN))
    monkeypatch.delenv("OWNER_OS_DATA_ENVIRONMENT", raising=False)
    assert "data_environment" not in client.get(PATH, headers=auth_header()).json()


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_only_get_is_allowed(client, configured, method):
    assert getattr(client, method)(PATH, headers=auth_header()).status_code == 405
    assert client.calls.summary == 0


# ------------------------------------------------------------------ transport and limits


def test_plain_http_from_a_non_loopback_client_is_refused(configured, monkeypatch):
    import main

    monkeypatch.setattr(owner_os_summary, "read_summary", lambda: FAKE_SUMMARY)
    monkeypatch.setattr(owner_os_summary, "consume", lambda *args: None)
    http = TestClient(main.app, base_url="http://leia.example.com")
    assert http.get(PATH, headers=auth_header()).status_code == 403
    http = TestClient(main.app, base_url="http://leia.example.com", headers={"X-Forwarded-Proto": "https"})
    assert http.get(PATH, headers=auth_header()).status_code == 200


def test_plain_http_is_allowed_only_between_loopback_addresses():
    def request(client, host):
        return SimpleNamespace(headers={}, client=SimpleNamespace(host=client),
                               url=SimpleNamespace(scheme="http", hostname=host))
    assert owner_os_summary._is_https(request("127.0.0.1", "127.0.0.1"))
    assert owner_os_summary._is_https(request("::1", "localhost"))
    assert not owner_os_summary._is_https(request("10.0.0.5", "127.0.0.1"))
    assert not owner_os_summary._is_https(request("127.0.0.1", "leia.example.com"))


def test_rate_limit_returns_429_with_retry_after(client, configured, monkeypatch):
    def full(*args):
        raise rate_limits.LimitReached("owner_os_summary", 17)
    monkeypatch.setattr(owner_os_summary, "consume", full)
    response = client.get(PATH, headers=auth_header())
    assert response.status_code == 429 and response.headers["retry-after"] == "17"
    assert client.calls.summary == 0


def test_limiter_outage_fails_closed(client, configured, monkeypatch):
    from fastapi import HTTPException

    def down(*args):
        raise HTTPException(503, "Request limits are unavailable.")
    monkeypatch.setattr(owner_os_summary, "consume", down)
    response = client.get(PATH, headers=auth_header())
    assert response.status_code == 503 and client.calls.summary == 0


def test_database_outage_returns_503_and_recovers(client, configured, monkeypatch):
    state = {"down": True}

    def summary():
        if state["down"]:
            raise owner_os_summary.SummaryUnavailable
        return FAKE_SUMMARY
    monkeypatch.setattr(owner_os_summary, "read_summary", summary)
    response = client.get(PATH, headers=auth_header())
    assert response.status_code == 503 and response.headers["retry-after"] == "5"
    assert "Summary is temporarily unavailable" in response.text
    state["down"] = False
    assert client.get(PATH, headers=auth_header()).status_code == 200


def test_request_log_has_token_id_but_no_token(client, configured):
    records = []
    handler = logging.Handler()
    handler.emit = lambda record: records.append(record.getMessage())
    owner_os_summary.logger.addHandler(handler)
    try:
        client.get(PATH, headers=auth_header())
        client.get(PATH, headers=auth_header("y" * 40))
    finally:
        owner_os_summary.logger.removeHandler(handler)
    events = [json.loads(r) for r in records if "owner_os.request" in r]
    assert [(e["status"], e["token_id"]) for e in events] == [(200, "primary"), (401, None)]
    assert not any(TOKEN in r or "y" * 40 in r for r in records)


# ------------------------------------------------------------------ database integration (synthetic)


@pytest.fixture(scope="module")
def db():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to the disposable leia_owner_os_test database.")

    def connect():
        return psycopg.connect(url, row_factory=dict_row)

    with connect() as connection:
        name = connection.execute("SELECT current_database() AS name").fetchone()["name"]
        if name not in ALLOWED_DATABASES:
            pytest.skip("Runs only against the disposable leia_owner_os_test database.")
        if connection.execute("SELECT to_regclass('public.users') AS t").fetchone()["t"]:
            pytest.fail("TEST_DATABASE_URL must point to an empty disposable database.")
        connection.execute("""CREATE TABLE public.users (
            id UUID PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL,
            role TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP);""")

    modules = [auth, migrate_crm, owner_os_summary, rate_limits]
    originals = [(module, module.get_connection) for module in modules]
    try:
        for module, _ in originals:
            module.get_connection = connect
        migrate_crm.migrate()
        yield SimpleNamespace(connect=connect)
    finally:
        for module, original in originals:
            module.get_connection = original


# Distinctive invented values: none of them may appear in the summary.
PII = {"name": "Synthetic Enquirer Zqx", "phone": "+919812345678", "email": "zqx.synthetic@example.test",
       "title": "TEST Synthetic Villa Zqx", "owner": "Synthetic Owner Zqx", "owner_phone": "+919800000777"}


def seed(db):
    """Properties in every status, and enquiries around the Asia/Kolkata day boundaries."""
    user = uuid4()
    with db.connect() as connection:
        connection.execute("DELETE FROM property_enquiries")
        connection.execute("DELETE FROM property_private_details")
        connection.execute("DELETE FROM property_lifecycle_events")
        connection.execute("DELETE FROM properties")
        connection.execute("INSERT INTO users (id, name, email, role) VALUES (%s, 'Synthetic Agent', %s, 'agent')",
                           (user, f"{user}@example.test"))
        rows = [("approved", "available")] * 3 + [("approved", "sold"), ("approved", "withdrawn"),
                                                    ("draft", "available"), ("submitted", "available"),
                                                    ("rejected", "available"), ("archived", "available")]
        ids = []
        for status, availability in rows:
            property_id = uuid4()
            ids.append(property_id)
            connection.execute(
                """INSERT INTO properties (id, created_by, title, property_type, status, availability)
                   VALUES (%s, %s, %s, 'flat', %s, %s)""", (property_id, user, PII["title"], status, availability))
            connection.execute(
                "INSERT INTO property_private_details (property_id, owner_name, owner_phone) VALUES (%s, %s, %s)",
                (property_id, PII["owner"], PII["owner_phone"]))
        start = connection.execute(
            "SELECT (date_trunc('day', now() AT TIME ZONE 'Asia/Kolkata') AT TIME ZONE 'Asia/Kolkata') AS s"
        ).fetchone()["s"]
        offsets = ["-1 second", "0 seconds", "6 hours", "1 day - 1 second", "1 day"]  # counted: 3 of 5
        for offset in offsets:
            connection.execute(
                """INSERT INTO property_enquiries (id, property_id, customer_name, phone, email, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s::timestamptz + %s::interval)""",
                (uuid4(), ids[0], PII["name"], PII["phone"], PII["email"], start, offset))
    return {"total": 9, "approved": 5, "approved_available": 3, "enquiries_today": 3}


@pytest.fixture
def live(db, configured, monkeypatch):
    import main

    with db.connect() as connection:
        connection.execute("DELETE FROM request_limits")
    expected = seed(db)
    return SimpleNamespace(http=TestClient(main.app, base_url="https://testserver"), expected=expected, db=db)


def test_counts_from_a_synthetic_database(live):
    response = live.http.get(PATH, headers=auth_header())
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["properties"] == {"total": 9, "approved": 5, "approved_available": 3}
    assert body["enquiries"] == {"today_total": 3}
    assert body["health"]["status"] == "healthy" and body["data_environment"] == "synthetic"
    assert body["system_id"] == "leia" and body["timezone"] == "Asia/Kolkata"


def test_business_date_is_the_local_day_of_generated_at(live):
    """Owner OS v1.0 rejects a summary whose business_date is not generated_at's Asia/Kolkata day, so both
    come from one database instant and can never straddle midnight."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    body = live.http.get(PATH, headers=auth_header()).json()
    generated = datetime.fromisoformat(body["generated_at"].replace("Z", "+00:00"))
    assert generated.tzinfo is not None
    assert body["business_date"] == generated.astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat()


def test_generated_at_falls_back_to_the_clock_without_a_database_value():
    from datetime import datetime, timezone

    import owner_os_summary

    fixed = datetime(2026, 12, 11, 18, 29, 59, tzinfo=timezone.utc)
    assert owner_os_summary._generated_at({"generated_at": fixed}) == fixed
    assert owner_os_summary._generated_at({}).tzinfo is not None


def test_counts_match_leias_own_published_rule(live):
    with live.db.connect() as connection:
        published = connection.execute(
            "SELECT count(*) AS n FROM properties WHERE status = 'approved' AND availability = 'available'"
        ).fetchone()["n"]
    assert live.http.get(PATH, headers=auth_header()).json()["properties"]["approved_available"] == published


def test_response_contains_no_personal_data(live):
    text = live.http.get(PATH, headers=auth_header()).text
    for value in PII.values():
        assert value not in text and value.lower() not in text.lower()
    with live.db.connect() as connection:
        ids = [str(r["id"]) for r in connection.execute("SELECT id FROM properties UNION ALL "
                                                         "SELECT id FROM property_enquiries")]
    assert not any(i in text for i in ids)
    keys = set()

    def walk(value):
        if isinstance(value, dict):
            for key, inner in value.items():
                keys.add(key)
                walk(inner)
    walk(json.loads(text))
    assert keys <= {"contract_version", "system_id", "generated_at", "business_date", "timezone", "health",
                    "status", "components", "database", "properties", "total", "approved", "approved_available",
                    "enquiries", "today_total", "data_environment"}


def test_rate_limit_enforced_through_the_database(live):
    for _ in range(60):
        assert live.http.get(PATH, headers=auth_header()).status_code == 200
    response = live.http.get(PATH, headers=auth_header())
    assert response.status_code == 429 and int(response.headers["retry-after"]) >= 1


def test_statement_timeout_returns_503(live, monkeypatch):
    monkeypatch.setattr(owner_os_summary, "SUMMARY_SQL",
                        owner_os_summary.SUMMARY_SQL.replace("FROM public.properties",
                                                             "FROM public.properties, pg_sleep(3)"))
    response = live.http.get(PATH, headers=auth_header())
    assert response.status_code == 503 and response.headers["retry-after"] == "5"


def test_enquiry_count_timeout_degrades_and_omits_the_block(live, monkeypatch):
    monkeypatch.setattr(owner_os_summary, "ENQUIRIES_SQL",
                        owner_os_summary.ENQUIRIES_SQL.replace("FROM public.property_enquiries",
                                                               "FROM public.property_enquiries, pg_sleep(3)"))
    body = live.http.get(PATH, headers=auth_header()).json()
    assert "enquiries" not in body, "an unavailable count must be omitted, never sent as zero"
    assert body["health"]["status"] == "degraded" and body["properties"]["total"] == 9


def test_summary_transaction_is_read_only(live, monkeypatch):
    monkeypatch.setattr(owner_os_summary, "SUMMARY_SQL",
                        "WITH x AS (DELETE FROM public.properties RETURNING 1) " + owner_os_summary.SUMMARY_SQL)
    assert live.http.get(PATH, headers=auth_header()).status_code == 503
    with live.db.connect() as connection:
        assert connection.execute("SELECT count(*) AS n FROM properties").fetchone()["n"] == 9


def test_database_outage_and_recovery(live, monkeypatch):
    def broken():
        raise psycopg.OperationalError("connection refused")
    monkeypatch.setattr(owner_os_summary, "get_connection", broken)
    assert live.http.get(PATH, headers=auth_header()).status_code == 503
    monkeypatch.setattr(owner_os_summary, "get_connection", live.db.connect)
    assert live.http.get(PATH, headers=auth_header()).status_code == 200


# ---- Shared Owner OS contract ------------------------------------------------------------------
# contracts/owner-os-summary-v1.schema.json and contracts/schema_check.py are byte-identical copies of
# the Owner OS repository's contracts/owner-os-summary/v1/leia.schema.json and contracts/schema_check.py
# (Owner OS verifies the copies). Owner OS tests its adapter against the same schema, so renaming,
# retyping or adding a field on either side fails a test.
CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"
sys.path.insert(0, str(CONTRACTS))
import schema_check  # noqa: E402

CONTRACT = schema_check.load(CONTRACTS / "owner-os-summary-v1.schema.json")


def test_contract_route_output_conforms_without_a_database(client, configured):
    body = client.get(PATH, headers=auth_header()).json()
    assert body["data_environment"] == "synthetic"
    assert schema_check.errors(CONTRACT, body) == []


def test_contract_checker_rejects_renamed_retyped_and_personal_fields():
    assert schema_check.errors(CONTRACT, FAKE_SUMMARY) == []
    for bad in ({**FAKE_SUMMARY, "properties": {"total_count": 5}},
                {**FAKE_SUMMARY, "enquiries": {"today_total": "1"}},
                {**FAKE_SUMMARY, "phone": "+910000000000"},
                {**FAKE_SUMMARY, "data_environment": "prod"}):
        assert schema_check.errors(CONTRACT, bad)


def test_contract_real_database_response_conforms(live):
    body = live.http.get(PATH, headers=auth_header()).json()
    assert schema_check.errors(CONTRACT, body) == []
