from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from psycopg.errors import ForeignKeyViolation

from test_crm import database  # noqa: F401

import account_deletion
import auth
import native_sessions
import rate_limits
from deletion_ledger import GENESIS, local_checkpoint
from test_deletion_ledger import journal  # noqa: F401


PASSWORD = "synthetic-account-password"


@pytest.fixture
def deletion_api(database, monkeypatch):
    for module in (account_deletion, auth, native_sessions, rate_limits):
        monkeypatch.setattr(module, "get_connection", database)
    with database() as conn:
        # The legacy test fixture deliberately predates password_hash.
        conn.execute("ALTER TABLE public.users ADD COLUMN IF NOT EXISTS password_hash TEXT")
    app = FastAPI()
    app.include_router(account_deletion.router)
    app.include_router(auth.router)
    app.include_router(native_sessions.router)
    app.dependency_overrides[rate_limits.login_limit] = lambda: None
    with TestClient(app, client=(f"client-{uuid4()}", 50000)) as client:
        yield client, database


def new_account(connect, role="customer"):
    user_id = uuid4()
    email = f"{user_id.hex}@example.com"
    password_hash = auth.password_hasher.hash(PASSWORD)
    with connect() as conn:
        conn.execute("INSERT INTO users (id, name, email, password_hash, role) VALUES (%s, 'Synthetic', %s, %s, %s)",
                     (user_id, email, password_hash, role))
    return {"id": user_id, "email": email, "password_hash": password_hash, "role": role}


def request_for(user):
    return {"email": user["email"], "password": PASSWORD, "confirmed": True, "request_id": str(uuid4())}


def delete(client, data):
    return client.post("/auth/account-deletion", json=data)


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_customer_erasure_revokes_all_sessions_and_removes_chat(deletion_api):
    client, connect = deletion_api
    user = new_account(connect)
    unrelated = new_account(connect)
    payload = request_for(user)
    logins = {key: payload[key] for key in ("email", "password")}
    web = client.post("/auth/login", json=logins)
    native = client.post("/auth/native/login", json=logins)
    assert web.status_code == native.status_code == 200
    cookie = web.cookies.get(auth.COOKIE_NAME)
    token = native.json()["access_token"]
    refresh = native.json()["refresh_token"]
    conversation = uuid4()
    with connect() as conn:
        conn.execute("INSERT INTO conversations (id, user_id) VALUES (%s, %s)", (conversation, user["id"]))
        conn.execute("INSERT INTO chat_messages (conversation_id, role, content) VALUES (%s, 'user', 'synthetic')", (conversation,))
    assert client.get("/auth/me", headers=bearer(token)).status_code == 200

    response = delete(client, payload)
    assert response.status_code == 204 and response.headers["cache-control"] == "no-store"
    assert "Max-Age=0" in response.headers["set-cookie"]
    assert delete(client, payload).status_code == 204
    assert client.get("/auth/me", headers=bearer(token)).status_code == 401
    assert client.post("/auth/native/refresh", json={"refresh_token": refresh, "request_id": uuid4().hex}).status_code == 401
    assert client.post("/auth/refresh", headers={"X-LEIA-CSRF": "1", "Cookie": f"{auth.COOKIE_NAME}={cookie}"}).status_code == 401
    assert client.post("/auth/native/login", json=logins).status_code == 401
    with connect() as conn:
        for table, key, value in (("users", "id", user["id"]), ("auth_sessions", "user_id", user["id"]),
                                  ("conversations", "user_id", user["id"]), ("chat_messages", "conversation_id", conversation)):
            assert not conn.execute(f"SELECT 1 FROM {table} WHERE {key} = %s", (value,)).fetchone()
        assert conn.execute("SELECT 1 FROM users WHERE id = %s", (unrelated["id"],)).fetchone()
        records = conn.execute("SELECT * FROM customer_deletion_audit WHERE account_id = %s", (user["id"],)).fetchall()
        assert len(records) == 1 and set(records[0]) == {"account_id", "receipt_hash", "completed_at"}
        assert str(payload["request_id"]) not in str(records) and user["email"] not in str(records)


def test_repeat_from_two_requests_does_not_erase_recreated_account(deletion_api):
    client, connect = deletion_api
    original = new_account(connect)
    payload = request_for(original)
    with ThreadPoolExecutor(max_workers=2) as threads:
        assert list(threads.map(lambda _: delete(client, payload).status_code, range(2))) == [204, 204]
    replacement = new_account(connect)
    with connect() as conn:
        conn.execute("UPDATE users SET email = %s WHERE id = %s", (original["email"], replacement["id"]))
    assert delete(client, payload).status_code == 204
    with connect() as conn:
        assert conn.execute("SELECT 1 FROM users WHERE id = %s", (replacement["id"],)).fetchone()
        assert conn.execute("SELECT COUNT(*) AS n FROM customer_deletion_audit WHERE account_id = %s",
                            (original["id"],)).fetchone()["n"] == 1


def test_attribution_survives_but_tombstone_cannot_authenticate(deletion_api):
    client, connect = deletion_api
    prior_agent = new_account(connect)
    listing = uuid4()
    token = auth.create_access_token(prior_agent["id"])["access_token"]
    with connect() as conn:
        conn.execute("INSERT INTO properties (id, created_by, title, property_type) VALUES (%s, %s, 'Synthetic listing', 'flat')",
                     (listing, prior_agent["id"]))
    assert delete(client, request_for(prior_agent)).status_code == 204
    assert client.get("/auth/me", headers=bearer(token)).status_code == 401
    with connect() as conn:
        tombstone = conn.execute("SELECT * FROM users WHERE id = %s", (prior_agent["id"],)).fetchone()
        assert tombstone["account_deleted_at"] and tombstone["password_hash"] == ""
        assert tombstone["name"] == "Deleted customer" and tombstone["email"] != prior_agent["email"]
        assert conn.execute("SELECT created_by FROM properties WHERE id = %s", (listing,)).fetchone()["created_by"] == prior_agent["id"]
        with pytest.raises(HTTPException) as stale_login:
            auth.insert_login_session(conn.cursor(), prior_agent, "stale-login", datetime.now(timezone.utc) + timedelta(minutes=1))
        assert stale_login.value.status_code == 401
    with pytest.raises(ForeignKeyViolation), connect() as conn:
        conn.execute("INSERT INTO conversations (user_id) VALUES (%s)", (prior_agent["id"],))


def test_wrong_password_unknown_customer_and_staff_have_same_response(deletion_api):
    client, connect = deletion_api
    target = new_account(connect)
    agent = new_account(connect, "agent")
    admin = new_account(connect, "admin")
    failures = [delete(client, {**request_for(target), "password": "wrong"}),
                delete(client, request_for({"email": "absent@example.com"})),
                delete(client, request_for(agent)), delete(client, request_for(admin))]
    assert all(r.status_code == 401 and r.json() == failures[0].json() for r in failures)
    with connect() as conn:
        assert conn.execute("SELECT id FROM users WHERE id = ANY(%s)", ([u["id"] for u in (target, agent, admin)],)).fetchall()
        assert not conn.execute("SELECT 1 FROM customer_deletion_audit WHERE account_id = %s", (agent["id"],)).fetchone()


def test_confirmation_body_limit_origin_and_credential_echo(deletion_api):
    client, connect = deletion_api
    data = request_for(new_account(connect))
    assert delete(client, {**data, "confirmed": False}).status_code == 400
    malformed = delete(client, {**data, "request_id": "bad-uuid"})
    assert malformed.status_code == 400 and PASSWORD not in malformed.text
    assert client.post("/auth/account-deletion", json=data, headers={"Origin": "https://untrusted.example"}).status_code == 403
    assert client.post("/auth/account-deletion", data=data).status_code == 415
    assert delete(client, {**data, "password": "x" * 5000}).status_code == 413


def test_wrong_password_is_rate_limited_and_leaves_account_active(deletion_api):
    client, connect = deletion_api
    account = new_account(connect)
    data = {**request_for(account), "password": "wrong"}
    assert all(delete(client, data).status_code == 401 for _ in range(5))
    result = delete(client, request_for(account))
    assert result.status_code == 429 and int(result.headers["retry-after"]) > 0
    with connect() as conn:
        assert conn.execute("SELECT 1 FROM users WHERE id = %s", (account["id"],)).fetchone()


def test_api_durability_failure_and_retry(deletion_api, monkeypatch, journal):
    client, connect = deletion_api
    ledger, transport = journal
    monkeypatch.setenv("LEIA_DELETION_LEDGER_REQUIRED", "true")
    monkeypatch.setattr(account_deletion, "configured_ledger", lambda: ledger)
    user = new_account(connect)
    payload = request_for(user)
    transport.failure = "before"
    assert delete(client, payload).status_code == 503
    assert ledger.head() == GENESIS
    transport.failure = "after"
    assert delete(client, payload).status_code == 503
    assert ledger.head()[0] == 1
    with connect() as conn:
        assert local_checkpoint(conn) == GENESIS
        assert conn.execute("SELECT 1 FROM users WHERE id = %s", (user["id"],)).fetchone()
    transport.failure = None
    assert delete(client, payload).status_code == 204
    assert delete(client, payload).status_code == 204
    with connect() as conn:
        assert local_checkpoint(conn) == ledger.head()
        assert not conn.execute("SELECT 1 FROM users WHERE id = %s", (user["id"],)).fetchone()
