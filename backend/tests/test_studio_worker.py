"""Digital Studio render worker and review workflow (migration 016).

Integration tests need TEST_DATABASE_URL pointing at an empty, local, disposable
database named leia_studio_worker_test (conftest.py blocks every other
connection). Storage is a LocalStorage folder under pytest's tmp_path. The
renderer is replaced by a fast fake except in the FFmpeg end-to-end test.
"""

import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("JWT_SECRET", "isolated-test-secret-never-use-in-production-12345")

import auth  # noqa: E402
import crm  # noqa: E402
import marketing_jobs  # noqa: E402
import migrate_crm  # noqa: E402
import studio_provenance as provenance  # noqa: E402
import studio_review  # noqa: E402
import studio_storage  # noqa: E402
import studio_worker as worker  # noqa: E402
from auth import create_access_token  # noqa: E402
from studio_render.pipeline import RenderResult  # noqa: E402
from studio_render.script import ScriptError, build_script  # noqa: E402
from studio_render.storage_keys import parse_render_key, render_key  # noqa: E402
from studio_render.tools import ToolError  # noqa: E402

ALLOWED_DATABASES = {"leia_studio_worker_test"}


# ------------------------------------------------------------------ unit tests


def test_render_keys_are_per_attempt():
    job, attempt = uuid4(), uuid4()
    key = render_key(job, attempt, "mp4")
    assert key == f"renders/{job}/{attempt}.mp4"
    assert parse_render_key(key) == (job, attempt, "mp4")
    assert parse_render_key("renders/x/y.mp4") is None
    assert parse_render_key(f"walkthroughs/{attempt}.mp4") is None
    with pytest.raises(ValueError):
        render_key(job, attempt, "exe")


def test_backoff_is_bounded():
    low = SimpleNamespace(uniform=lambda a, b: a)
    high = SimpleNamespace(uniform=lambda a, b: b)
    assert worker.backoff_seconds(1, low) == 60
    assert worker.backoff_seconds(2, low) == 240
    assert worker.backoff_seconds(10, high) == int(1800 * 1.2)


def test_cleanup_decisions():
    now = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)
    hour, day, month = timedelta(hours=1), timedelta(hours=24), timedelta(days=30)

    def decide(row, age=timedelta(days=90)):
        return worker.should_delete(row, now - age, now, hour, day, month)

    def row(status, review=None, finished=None, reviewed=None):
        return {"id": uuid4(), "status": status, "review_status": review,
                "finished_at": finished, "reviewed_at": reviewed}

    old, recent = now - timedelta(days=60), now - timedelta(minutes=5)
    assert decide(row("running")) == (False, False)
    assert decide(row("succeeded", "pending_review", old, None)) == (False, False)
    assert decide(row("succeeded", "approved", old, old)) == (False, False)
    assert decide(row("abandoned", None, recent)) == (False, True)
    assert decide(row("abandoned", None, old)) == (True, True)
    assert decide(row("failed", None, old)) == (True, True)
    assert decide(row("succeeded", "rejected", old, recent)) == (False, True)
    assert decide(row("succeeded", "superseded", old, old)) == (True, True)
    assert decide(None, timedelta(hours=2)) == (False, False)  # unknown key, still young
    assert decide(None, timedelta(days=2)) == (True, False)


def test_local_links_are_signed_and_expire(tmp_path):
    key = f"renders/{uuid4()}/{uuid4()}.mp4"
    token, expires = studio_storage.sign_local(key, "inline", "a.mp4", ttl=300)
    assert studio_storage.verify_local(token)["k"] == key
    with pytest.raises(studio_storage.StorageError, match="expired"):
        studio_storage.verify_local(token, now=expires + 1)
    payload, signature = token.split(".")
    forged = studio_storage._b64(b'{"k":"renders/x","e":9999999999,"d":"inline","n":"a"}')
    with pytest.raises(studio_storage.StorageError):
        studio_storage.verify_local(f"{forged}.{signature}")
    with pytest.raises(studio_storage.StorageError):
        studio_storage.LocalStorage(tmp_path).path("../escape.mp4")


def test_worker_refuses_remote_targets(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@db.example.com/leia")
    monkeypatch.setenv("STUDIO_STORAGE", "local")
    with pytest.raises(SystemExit, match="non-local"):
        worker.check_targets(False, False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@localhost/leia_demo")
    monkeypatch.setenv("STUDIO_STORAGE", "s3")
    with pytest.raises(SystemExit, match="remote storage"):
        worker.check_targets(False, False)
    monkeypatch.setenv("STUDIO_STORAGE", "local")
    worker.check_targets(False, False)


def test_cli_refuses_output_inside_repo():
    from studio_render.cli import check_output_dir
    from studio_render.compose import ComposeError

    repo = Path(__file__).resolve().parents[2]
    with pytest.raises(ComposeError):
        check_output_dir(repo / "backend" / "renders")
    check_output_dir(repo / "studio-renders" / "x")


# ------------------------------------------------------------------ setup


@pytest.fixture(scope="module")
def database():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to an isolated disposable database.")

    def connect():
        return psycopg.connect(url, row_factory=dict_row)

    with connect() as connection:
        name = connection.execute("SELECT current_database() AS name").fetchone()["name"]
        if name not in ALLOWED_DATABASES:
            pytest.fail("Use an explicitly allowed disposable test database.")
        if connection.execute("SELECT to_regclass('public.users') AS t").fetchone()["t"]:
            pytest.fail("TEST_DATABASE_URL must point to an empty disposable database.")
        connection.execute("""CREATE TABLE public.users (
            id UUID PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL,
            role TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP);""")
    patched = (auth, crm, marketing_jobs, migrate_crm, studio_review, worker)
    originals = [module.get_connection for module in patched]
    try:
        for module in patched:
            module.get_connection = connect
        migrate_crm.migrate()
        migrate_crm.migrate()  # tracked rerun (including 016) must be harmless
        yield connect
    finally:
        for module, original in zip(patched, originals):
            module.get_connection = original


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_STORAGE", "local")
    monkeypatch.setenv("STUDIO_LOCAL_STORAGE_DIR", str(tmp_path / "store"))
    monkeypatch.delenv("MARKETING_JOBS_ENABLED", raising=False)
    return studio_storage.get_storage()


@pytest.fixture
def quiet_queue(database):
    """Each test starts with nothing queued or processing from earlier tests."""
    with database() as connection:
        connection.execute("""UPDATE marketing_jobs SET status = 'cancelled', current_attempt_id = NULL,
                                  locked_by = NULL, locked_until = NULL
                              WHERE status IN ('queued', 'processing', 'awaiting_review', 'approved');""")


@pytest.fixture(scope="module")
def http(database):
    app = FastAPI()
    app.include_router(crm.router)
    app.include_router(marketing_jobs.router)
    app.include_router(studio_review.router)
    app.include_router(studio_review.files_router)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def settings(tmp_path):
    logo = tmp_path / "test-logo-NOT-OFFICIAL.png"
    logo.write_bytes(b"logo")
    return worker.Settings(logo=logo, fonts_dir=tmp_path, voice="silent")


def make_user(connect, role):
    user = {"id": uuid4(), "name": f"Test {role}", "email": f"{uuid4()}@example.com", "role": role}
    with connect() as connection:
        connection.execute("INSERT INTO users (id, name, email, role) VALUES (%s, %s, %s, %s)",
                           (user["id"], user["name"], user["email"], user["role"]))
    return user


def headers(user):
    return {"Authorization": f"Bearer {create_access_token(user['id'])['access_token']}"}


def jpeg():
    out = BytesIO()
    Image.new("RGB", (64, 64), (20, 120, 80)).save(out, format="JPEG")
    return out.getvalue()


LISTING = {
    "title": "TEST Worker Residency", "property_type": "flat", "facing": "east",
    "locality": "Madhurawada", "city": "Visakhapatnam", "price": 6500000, "area_sqft": 1180,
    "bedrooms": 2, "listing_consent": True,
}


def approved_listing(database, http, storage, agent, admin, media=True):
    """Draft with a cover, a photo, a walkthrough object and a verified phone, then approve."""
    created = http.post("/staff/properties", json=LISTING, headers=headers(agent))
    assert created.status_code == 201, created.text
    listing = created.json()
    walk = uuid4()
    if not media:
        return _approve(database, http, agent, admin, listing)
    with database() as connection:
        connection.execute("INSERT INTO property_media (id, property_id, kind, content) VALUES (%s, %s, 'cover', %s)",
                           (uuid4(), listing["id"], jpeg()))
        connection.execute(
            "INSERT INTO property_media (id, property_id, kind, room, content) VALUES (%s, %s, 'photo', 'Living', %s)",
            (uuid4(), listing["id"], jpeg()))
        connection.execute(
            "INSERT INTO studio_walkthroughs (id, property_id, uploaded_by, bytes) VALUES (%s, %s, %s, 10)",
            (walk, listing["id"], agent["id"]))
        connection.execute(
            """UPDATE users SET studio_phone = '+919876543210', studio_phone_verified_at = now(),
                   studio_phone_verified_by = %s WHERE id = %s""", (admin["id"], agent["id"]))
    source = storage.root / "walk.mp4"
    source.write_bytes(b"walkthrough-bytes")
    storage.put_file(f"walkthroughs/{walk}.mp4", source, "video/mp4", "x")
    return _approve(database, http, agent, admin, listing)


def _approve(database, http, agent, admin, listing):
    submitted = http.post(f"/staff/properties/{listing['id']}/submit", json={"version": listing["version"]},
                          headers=headers(agent))
    assert submitted.status_code == 200, submitted.text
    approved = http.post(f"/staff/properties/{listing['id']}/approve",
                         json={"version": submitted.json()["version"]}, headers=headers(admin))
    assert approved.status_code == 200, approved.text
    with database() as connection:
        job = connection.execute("SELECT * FROM marketing_jobs WHERE property_id = %s",
                                 (listing["id"],)).fetchone()
    assert job["status"] == "queued"
    return listing, job


@pytest.fixture
def fake_render(monkeypatch):
    """Fast stand-in for the FFmpeg pipeline. Records the media it was given."""
    seen = {}

    def render(snapshot, *, media_dir, logo, fonts_dir, provider, run_dir, test_assets, blocked, should_abort):
        seen["media"] = sorted(p.name for p in Path(media_dir).iterdir())
        seen["test_assets"], seen["blocked"] = test_assets, blocked
        if seen.get("raise"):
            raise seen["raise"]
        run_dir.mkdir(parents=True, exist_ok=True)
        output = run_dir / "reel.mp4"
        output.write_bytes(b"fake-reel-" + uuid4().bytes)
        output.with_suffix(".srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nx\n", encoding="utf-8")
        report = {"passed": True, "publishable": not test_assets and blocked is None,
                  "banner": test_assets or blocked is not None, "publication_block": blocked, "checks": [],
                  "verdict": "INTERNAL TEST ONLY" if test_assets else "ok", "timeline_seconds": 24.5}
        return RenderResult(output, output.with_suffix(".srt"), build_script(snapshot), report, {},
                            provider.name, 225, 0)

    monkeypatch.setattr(worker, "render_reel", render)
    return seen


def job_row(database, job_id):
    with database() as connection:
        return connection.execute("SELECT * FROM marketing_jobs WHERE id = %s", (job_id,)).fetchone()


def render_row(database, render_id):
    with database() as connection:
        return connection.execute("SELECT * FROM marketing_renders WHERE id = %s", (render_id,)).fetchone()


def expire(database, job_id):
    with database() as connection:
        connection.execute("UPDATE marketing_jobs SET locked_until = clock_timestamp() - interval '1 second' "
                           "WHERE id = %s", (job_id,))


def make_due(database, job_id):
    with database() as connection:
        connection.execute("UPDATE marketing_jobs SET next_attempt_at = NULL WHERE id = %s", (job_id,))


def render_once(database, storage, settings, job_id, hooks=None):
    claim = worker.claim("test-worker")
    assert claim is not None and claim.job_id == job_id
    return claim, worker.process(claim, storage, settings, hooks=hooks)


# ------------------------------------------------------------------ worker


def test_happy_path_uploads_verifies_and_waits_for_review(database, http, storage, settings, fake_render,
                                                          quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    listing, job = approved_listing(database, http, storage, agent, admin)
    claim, outcome = render_once(database, storage, settings, job["id"])
    assert outcome == "awaiting_review"
    assert fake_render["test_assets"] is True  # placeholder logo detected
    assert len(fake_render["media"]) == 3  # cover + photo + walkthrough, named by media id
    render = render_row(database, claim.attempt_id)
    assert render["status"] == "succeeded" and render["review_status"] == "pending_review"
    assert render["object_key"] == render_key(job["id"], claim.attempt_id, "mp4")
    assert storage.sha256(render["object_key"]) == (render["sha256"], render["bytes"])
    assert storage.exists(render["captions_key"])
    assert len(render["input_fingerprint"]) == 64 and render["narration_chars"] == 225
    current = job_row(database, job["id"])
    assert current["status"] == "awaiting_review" and current["current_attempt_id"] is None
    assert current["locked_until"] is None and current["attempts"] == 1
    with database() as connection:
        history = [r["to_status"] for r in connection.execute(
            "SELECT to_status FROM marketing_job_transitions WHERE job_id = %s ORDER BY created_at",
            (job["id"],)).fetchall()]
    assert history == ["queued", "processing", "awaiting_review"]


def test_concurrent_claims_never_share_a_job(database, http, storage, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    jobs = {approved_listing(database, http, storage, agent, admin)[1]["id"] for _ in range(6)}
    claims, lock = [], threading.Lock()

    def drain(index):
        while True:
            found = worker.claim(f"w{index}")
            if found is None:
                return
            with lock:
                claims.append(found)

    threads = [threading.Thread(target=drain, args=(i,)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(c.job_id for c in claims) == sorted(jobs)
    assert len({c.attempt_id for c in claims}) == len(jobs)
    for found in claims:
        row = job_row(database, found.job_id)
        assert row["status"] == "processing" and row["current_attempt_id"] == found.attempt_id


def test_expired_lease_blocks_completion_before_reaping(database, http, storage, settings, fake_render,
                                                        quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    _, job = approved_listing(database, http, storage, agent, admin)
    claim = worker.claim("slow-worker")
    expire(database, job["id"])
    with pytest.raises(worker.LeaseLost):
        worker.heartbeat(claim)
    assert worker.process(claim, storage, settings) == "lease_lost"
    render = render_row(database, claim.attempt_id)
    assert render["status"] == "abandoned" and render["object_key"] is None  # nothing uploaded
    assert list(storage.list("renders/")) == []
    assert job_row(database, job["id"])["status"] == "processing"  # not reaped yet
    assert worker.reap() == 1
    reaped = job_row(database, job["id"])
    assert reaped["status"] == "queued" and reaped["next_attempt_at"] > datetime.now(timezone.utc)
    assert reaped["current_attempt_id"] is None


def test_stale_completion_after_reclaim_commits_nothing(database, http, storage, settings, fake_render,
                                                        quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    _, job = approved_listing(database, http, storage, agent, admin)
    first = worker.claim("worker-a")
    reclaimed = {}

    def lose_lease_and_reclaim():
        expire(database, job["id"])
        worker.reap()
        make_due(database, job["id"])
        reclaimed["claim"] = worker.claim("worker-b")

    assert worker.process(first, storage, settings, hooks={"before_commit": lose_lease_and_reclaim}) == "lease_lost"
    second = reclaimed["claim"]
    assert second.attempt_id != first.attempt_id and second.attempt_no == 2
    stale = render_row(database, first.attempt_id)
    assert stale["status"] == "abandoned" and stale["review_status"] is None
    assert storage.exists(stale["object_key"])  # uploaded, never committed: an owned orphan
    assert job_row(database, job["id"])["current_attempt_id"] == second.attempt_id
    assert worker.process(second, storage, settings) == "awaiting_review"
    assert render_row(database, second.attempt_id)["review_status"] == "pending_review"
    counts = worker.cleanup(storage, abandoned_grace=timedelta(0))
    assert not storage.exists(stale["object_key"])
    assert storage.exists(render_row(database, second.attempt_id)["object_key"])
    assert counts["deleted"] >= 2  # stale mp4 + srt
    assert render_row(database, first.attempt_id)["purged_at"] is not None


class Crash(BaseException):
    """Simulates the worker process dying (not caught by the worker's handlers)."""


def test_crash_after_upload_recovers_and_cleans_up(database, http, storage, settings, fake_render, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    _, job = approved_listing(database, http, storage, agent, admin)
    claim = worker.claim("crashing-worker")

    def crash():
        raise Crash()

    with pytest.raises(Crash):
        worker.process(claim, storage, settings, hooks={"after_upload": crash})
    orphan = render_row(database, claim.attempt_id)
    assert orphan["status"] == "running" and storage.exists(orphan["object_key"])
    # While the attempt is running, cleanup must keep its object.
    worker.cleanup(storage, abandoned_grace=timedelta(0), orphan_grace=timedelta(0))
    assert storage.exists(orphan["object_key"])
    expire(database, job["id"])
    assert worker.reap() == 1
    assert render_row(database, claim.attempt_id)["status"] == "abandoned"
    make_due(database, job["id"])
    new_claim, outcome = render_once(database, storage, settings, job["id"])
    assert outcome == "awaiting_review" and new_claim.attempt_no == 2
    worker.cleanup(storage, abandoned_grace=timedelta(0))
    assert not storage.exists(orphan["object_key"])
    assert storage.exists(render_row(database, new_claim.attempt_id)["object_key"])


def test_bounded_retries_and_permanent_failures(database, http, storage, settings, fake_render, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    _, job = approved_listing(database, http, storage, agent, admin)
    fake_render["raise"] = ToolError("ffmpeg failed (1)")
    outcomes = []
    for _ in range(3):
        make_due(database, job["id"])
        outcomes.append(render_once(database, storage, settings, job["id"])[1])
    assert outcomes == ["queued", "queued", "failed"]
    failed = job_row(database, job["id"])
    assert failed["attempts"] == 3 and "ToolError" in failed["last_error"]
    assert worker.claim("w") is None  # failed jobs are never claimed

    _, other = approved_listing(database, http, storage, agent, admin)
    fake_render["raise"] = ScriptError("Missing verified facts: price")
    assert render_once(database, storage, settings, other["id"])[1] == "failed"  # no retry
    assert job_row(database, other["id"])["attempts"] == 1


def test_withdrawn_listing_is_not_claimed(database, http, storage, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    listing, job = approved_listing(database, http, storage, agent, admin)
    with database() as connection:
        connection.execute("UPDATE properties SET availability = 'sold' WHERE id = %s", (listing["id"],))
    assert worker.claim("w") is None
    assert job_row(database, job["id"])["status"] == "cancelled"


# ------------------------------------------------------------------ review API


def rendered_job(database, http, storage, settings, agent, admin):
    listing, job = approved_listing(database, http, storage, agent, admin)
    claim, outcome = render_once(database, storage, settings, job["id"])
    assert outcome == "awaiting_review"
    return listing, job_row(database, job["id"]), claim.attempt_id


def link(http, user, render_id, purpose="preview"):
    return http.post(f"/staff/marketing/renders/{render_id}/link", json={"purpose": purpose}, headers=headers(user))


def test_review_permissions_preview_approve_download(database, http, storage, settings, fake_render, quiet_queue):
    agent, other, admin = (make_user(database, r) for r in ("agent", "agent", "admin"))
    customer = make_user(database, "customer")
    _, job, render_id = rendered_job(database, http, storage, settings, agent, admin)

    assert http.get(f"/staff/marketing/jobs/{job['id']}/renders").status_code == 401
    assert http.get(f"/staff/marketing/jobs/{job['id']}/renders", headers=headers(customer)).status_code == 403
    assert http.get(f"/staff/marketing/jobs/{job['id']}/renders", headers=headers(other)).json() == []
    assert len(http.get(f"/staff/marketing/jobs/{job['id']}/renders", headers=headers(agent)).json()) == 1
    assert link(http, other, render_id).status_code == 404
    assert link(http, agent, render_id).status_code == 403  # agents only get approved reels
    body = {"version": job["version"]}
    assert http.post(f"/staff/marketing/renders/{render_id}/approve", json=body,
                     headers=headers(agent)).status_code == 403

    preview = link(http, admin, render_id)
    assert preview.status_code == 200, preview.text
    data = preview.json()
    assert data["ttl_seconds"] == 300 and data["internal_test"] is True
    assert data["filename"].startswith("INTERNAL-TEST-leia-")
    fetched = http.get(data["url"])
    assert fetched.status_code == 200 and fetched.content.startswith(b"fake-reel-")
    assert fetched.headers["content-disposition"].startswith("inline")
    assert http.get(data["url"] + "x").status_code == 404  # tampered token

    stale = http.post(f"/staff/marketing/renders/{render_id}/approve", json={"version": job["version"] - 1},
                      headers=headers(admin))
    assert stale.status_code == 409
    approved = http.post(f"/staff/marketing/renders/{render_id}/approve", json=body, headers=headers(admin))
    assert approved.status_code == 200, approved.text
    assert approved.json()["changed"] is True and approved.json()["job"]["status"] == "approved"
    again = http.post(f"/staff/marketing/renders/{render_id}/approve", json=body, headers=headers(admin))
    assert again.status_code == 200 and again.json()["changed"] is False  # repeat approval is safe

    download = link(http, agent, render_id, "download")
    assert download.status_code == 200
    got = http.get(download.json()["url"])
    assert got.status_code == 200 and got.headers["content-disposition"].startswith("attachment")


def test_concurrent_approval_of_one_render(database, http, storage, settings, fake_render, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    _, job, render_id = rendered_job(database, http, storage, settings, agent, admin)
    results = []
    from fastapi import Response

    def approve():  # each thread runs the real handler on its own database connection
        outcome = studio_review.approve_render(render_id, studio_review.Approve(version=job["version"]),
                                               Response(), user=admin)
        results.append((200, outcome["changed"]))

    threads = [threading.Thread(target=approve) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results, key=str) == sorted([(200, True)] + [(200, False)] * 3, key=str)
    with database() as connection:
        approved = connection.execute("SELECT count(*) AS n FROM marketing_renders WHERE job_id = %s "
                                      "AND review_status = 'approved'", (job["id"],)).fetchone()["n"]
    assert approved == 1


def test_replacement_requires_explicit_approval_and_keeps_current(database, http, storage, settings,
                                                                  fake_render, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    _, job, first = rendered_job(database, http, storage, settings, agent, admin)
    approve = lambda rid, version, replace=False: http.post(  # noqa: E731
        f"/staff/marketing/renders/{rid}/approve", json={"version": version, "replace": replace},
        headers=headers(admin))
    assert approve(first, job["version"]).status_code == 200

    # Regenerate: a new render cycle with its own retry budget; the approved render stays current.
    job = job_row(database, job["id"])
    regen = http.post(f"/staff/marketing/jobs/{job['id']}/regenerate", json={"version": job["version"]},
                      headers=headers(admin))
    assert regen.status_code == 200 and regen.json()["status"] == "queued"
    assert job_row(database, job["id"])["attempts"] == 0
    second_claim, _ = render_once(database, storage, settings, job["id"])
    second = second_claim.attempt_id
    job = job_row(database, job["id"])
    assert link(http, agent, first, "download").status_code == 200  # still downloadable
    refused = approve(second, job["version"])
    assert refused.status_code == 409 and "replace" in refused.json()["detail"]

    # Reject the replacement: the job returns to approved with the first render current.
    rejected = http.post(f"/staff/marketing/renders/{second}/reject", json={"version": job["version"]},
                         headers=headers(admin))
    assert rejected.status_code == 200 and rejected.json()["job"]["status"] == "approved"
    assert render_row(database, first)["review_status"] == "approved"
    assert link(http, admin, second).status_code == 409  # rejected: no longer available

    # Regenerate again and replace explicitly.
    job = job_row(database, job["id"])
    http.post(f"/staff/marketing/jobs/{job['id']}/regenerate", json={"version": job["version"]},
              headers=headers(admin))
    third = render_once(database, storage, settings, job["id"])[0].attempt_id
    job = job_row(database, job["id"])
    replaced = approve(third, job["version"], replace=True)
    assert replaced.status_code == 200, replaced.text
    assert render_row(database, first)["review_status"] == "superseded"
    assert render_row(database, third)["review_status"] == "approved"
    assert link(http, agent, first, "download").status_code == 403

    # The database refuses two current approved renders for one listing version.
    with pytest.raises(psycopg.errors.UniqueViolation):
        with database() as connection:
            connection.execute("UPDATE marketing_renders SET review_status = 'approved', reviewed_at = now() "
                               "WHERE id = %s", (first,))


def test_reject_and_regenerate_resets_retry_budget(database, http, storage, settings, fake_render, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    _, job, render_id = rendered_job(database, http, storage, settings, agent, admin)
    response = http.post(f"/staff/marketing/renders/{render_id}/reject",
                         json={"version": job["version"], "regenerate": True, "note": "Wrong pace"},
                         headers=headers(admin))
    assert response.status_code == 200 and response.json()["job"]["status"] == "queued"
    row = job_row(database, job["id"])
    assert row["attempts"] == 0 and row["last_error"] is None
    assert render_row(database, render_id)["review_note"] == "Wrong pace"
    with database() as connection:  # park the requeued job so the next claim takes the new one
        connection.execute("UPDATE marketing_jobs SET status = 'cancelled' WHERE id = %s", (job["id"],))
    _, other_job, other_render = rendered_job(database, http, storage, settings, agent, admin)
    final = http.post(f"/staff/marketing/renders/{other_render}/reject", json={"version": other_job["version"]},
                      headers=headers(admin))
    assert final.json()["job"]["status"] == "cancelled"  # nothing approved to fall back to


def test_links_recheck_listing_eligibility(database, http, storage, settings, fake_render, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    listing, job, render_id = rendered_job(database, http, storage, settings, agent, admin)
    issued = link(http, admin, render_id).json()["url"]
    with database() as connection:
        connection.execute("UPDATE users SET studio_phone = '+919000000000' WHERE id = %s", (agent["id"],))
    changed = link(http, admin, render_id)
    assert changed.status_code == 409 and "phone" in changed.json()["detail"]
    blocked = http.post(f"/staff/marketing/renders/{render_id}/approve", json={"version": job["version"]},
                        headers=headers(admin))
    assert blocked.status_code == 409
    with database() as connection:
        connection.execute("UPDATE users SET studio_phone = '+919876543210' WHERE id = %s", (agent["id"],))
        connection.execute("UPDATE properties SET availability = 'sold' WHERE id = %s", (listing["id"],))
    assert link(http, admin, render_id).status_code == 409
    assert http.get(issued).status_code == 404  # local links die immediately on withdrawal


def test_metrics(database, http, storage, settings, fake_render, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    rendered_job(database, http, storage, settings, agent, admin)
    assert http.get("/staff/marketing/studio/metrics", headers=headers(agent)).status_code == 403
    data = http.get("/staff/marketing/studio/metrics", headers=headers(admin)).json()
    assert data["queue"]["awaiting_review"] >= 1
    assert data["renders_7d"]["succeeded_7d"] >= 1 and data["renders_7d"]["p50_ms"] is not None
    assert data["narration_month"]["chars"] >= 225


@pytest.mark.skipif(not (os.getenv("LEIA_FFMPEG_DIR") and os.getenv("LEIA_STUDIO_FONTS")),
                    reason="needs LEIA_FFMPEG_DIR and LEIA_STUDIO_FONTS")
def test_real_render_through_worker(database, http, storage, tmp_path, quiet_queue):
    """End to end with FFmpeg: placeholder footage and logo, silent voice."""
    from studio_render import placeholders

    assets = placeholders.create(tmp_path / "assets")
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    listing, job = approved_listing(database, http, storage, agent, admin)
    walk = next(m["id"] for m in job["property_snapshot"]["media"] if m["kind"] == "walkthrough")
    storage.put_file(f"walkthroughs/{walk}.mp4", Path(assets["media_dir"]) / f"{placeholders.IDS['walkthrough']}.mp4",
                     "video/mp4", "x")
    with database() as connection:  # use realistic stills instead of tiny squares
        for row in connection.execute("SELECT id FROM property_media WHERE property_id = %s",
                                      (listing["id"],)).fetchall():
            connection.execute("UPDATE property_media SET content = %s WHERE id = %s",
                               ((Path(assets["media_dir"]) / f"{placeholders.IDS['cover']}.jpg").read_bytes(),
                                row["id"]))
    settings = worker.Settings(logo=Path(assets["logo"]), fonts_dir=Path(os.environ["LEIA_STUDIO_FONTS"]),
                               voice="silent")
    claim, outcome = render_once(database, storage, settings, job["id"])
    assert outcome == "awaiting_review", job_row(database, job["id"])["last_error"]
    render = render_row(database, claim.attempt_id)
    assert render["qc"]["passed"] is True and render["qc"]["publishable"] is False
    assert storage.sha256(render["object_key"])[0] == render["sha256"]


# ------------------------------------------------------------------ targeting, dry run, stale versions


def test_scope_refuses_untargeted_remote_runs(monkeypatch):
    def args(**kw):
        base = dict(once=False, loop=False, reap=False, cleanup=False, dry_run=False, job_id=None, property_id=None)
        base.update(kw)
        return SimpleNamespace(**base)

    monkeypatch.setenv("DATABASE_URL", "postgresql://u@db.example.com/leia")
    for bad in (args(once=True), args(reap=True), args(loop=True)):
        with pytest.raises(SystemExit, match="non-local"):
            worker.check_scope(bad)
    worker.check_scope(args(once=True, job_id=uuid4()))
    worker.check_scope(args(dry_run=True))
    with pytest.raises(SystemExit, match="--once, --dry-run or --reap"):
        worker.check_scope(args(cleanup=True, job_id=uuid4()))
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@localhost/leia_demo")
    worker.check_scope(args(once=True))  # local runs may still pick any job
    with pytest.raises(SystemExit, match="--once, --dry-run or --reap"):
        worker.check_scope(args(loop=True, property_id=uuid4()))


def test_targeted_claim_leaves_other_jobs_untouched(database, http, storage, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    older_listing, older = approved_listing(database, http, storage, agent, admin)
    newer_listing, newer = approved_listing(database, http, storage, agent, admin)
    claim = worker.claim("w", job_id=newer["id"])
    assert claim is not None and claim.job_id == newer["id"]  # not the older, first-in-line job
    untouched = job_row(database, older["id"])
    assert untouched["status"] == "queued" and untouched["version"] == older["version"]
    assert worker.claim("w", job_id=newer["id"]) is None  # already processing: no second claim
    by_listing = worker.claim("w", property_id=older_listing["id"])
    assert by_listing is not None and by_listing.job_id == older["id"]
    assert worker.claim("w", property_id=newer_listing["id"]) is None


def test_targeted_concurrent_claims_render_once(database, http, storage, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    _, job = approved_listing(database, http, storage, agent, admin)
    results, barrier = [], threading.Barrier(4)

    def run():
        barrier.wait()
        results.append(worker.claim(f"w-{threading.get_ident()}", job_id=job["id"]))

    threads = [threading.Thread(target=run) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len([r for r in results if r is not None]) == 1
    with database() as connection:
        assert connection.execute("SELECT count(*) AS n FROM marketing_renders WHERE job_id = %s",
                                  (job["id"],)).fetchone()["n"] == 1


def test_listing_without_media_is_cancelled_not_rendered(database, http, storage, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    _, job = approved_listing(database, http, storage, agent, admin, media=False)
    assert job["property_snapshot"]["media"] == []
    assert worker.claim("w", job_id=job["id"]) is None
    row = job_row(database, job["id"])
    assert row["status"] == "cancelled" and row["attempts"] == 0
    with database() as connection:
        assert connection.execute("SELECT count(*) AS n FROM marketing_renders WHERE job_id = %s",
                                  (job["id"],)).fetchone()["n"] == 0
        reason = connection.execute("SELECT reason FROM marketing_job_transitions WHERE job_id = %s "
                                    "ORDER BY created_at DESC LIMIT 1", (job["id"],)).fetchone()["reason"]
    assert "no photos or walkthrough" in reason


def test_outdated_version_job_is_cancelled_and_current_one_claimed(database, http, storage, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    listing, current = approved_listing(database, http, storage, agent, admin)
    old_id = uuid4()
    with database() as connection:  # a job left over from an earlier approved version, first in line
        connection.execute(
            """INSERT INTO marketing_jobs (id, property_id, property_version, job_type, status, property_snapshot,
                   created_at)
               SELECT %s, property_id, property_version - 1, job_type, 'queued', property_snapshot,
                      created_at - interval '1 day'
               FROM marketing_jobs WHERE id = %s""", (old_id, current["id"]))
    claim = worker.claim("w", property_id=listing["id"])
    assert claim is not None and claim.job_id == current["id"]
    assert job_row(database, old_id)["status"] == "cancelled"


def test_listing_edit_during_render_never_reaches_review(database, http, storage, settings, fake_render,
                                                         quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    listing, job = approved_listing(database, http, storage, agent, admin)

    def edit_listing():
        with database() as connection:
            connection.execute("UPDATE properties SET version = version + 1 WHERE id = %s", (listing["id"],))

    claim, outcome = render_once(database, storage, settings, job["id"], hooks={"before_commit": edit_listing})
    assert outcome == "failed"
    render = render_row(database, claim.attempt_id)
    assert render["status"] == "failed" and render["review_status"] is None
    row = job_row(database, job["id"])
    assert row["status"] == "failed" and "Listing changed during render" in row["last_error"]
    assert row["current_attempt_id"] is None


def table_state(database, job_id):
    with database() as connection:
        return {
            "job": connection.execute("SELECT status, version, attempts, locked_until, current_attempt_id "
                                      "FROM marketing_jobs WHERE id = %s", (job_id,)).fetchone(),
            "jobs": connection.execute("SELECT count(*) AS n, max(updated_at) AS t FROM marketing_jobs").fetchone(),
            "renders": connection.execute("SELECT count(*) AS n FROM marketing_renders").fetchone(),
            "transitions": connection.execute("SELECT count(*) AS n FROM marketing_job_transitions").fetchone(),
        }


def test_dry_run_is_read_only_and_reports_the_job(database, http, storage, settings, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    _, other = approved_listing(database, http, storage, agent, admin)
    _, job = approved_listing(database, http, storage, agent, admin)
    stuck = worker.claim("w", job_id=other["id"])  # an expired lease a real run would reap
    expire(database, stuck.job_id)
    before = table_state(database, job["id"])
    report = worker.inspect(job_id=job["id"], storage=storage, settings=settings)
    assert report["would_claim"] is True, report
    assert report["job"]["job_id"] == str(job["id"]) and report["job"]["photos"] == 2
    assert report["job"]["walkthroughs"] == 1
    assert {c["check"] for c in report["checks"] if not c["ok"]} == {
        "logo_official", "narration", "listing_verified_for_publication"}
    assert "+91" not in json.dumps(report)  # no phone numbers in the report
    assert table_state(database, job["id"]) == before
    assert job_row(database, other["id"])["status"] == "processing"  # dry run never reaps


def test_dry_run_runs_in_a_read_only_transaction(database, monkeypatch):
    seen = []

    class Spy:
        def __init__(self, inner):
            self.inner = inner

        def execute(self, query, *args):
            seen.append(" ".join(str(query).split()))
            return self.inner.execute(query, *args)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return self.inner.__exit__(*exc)

    class Conn:
        def __enter__(self):
            self.inner = database().__enter__()
            return self

        def cursor(self):
            return Spy(self.inner.cursor())

        def __exit__(self, *exc):
            return self.inner.__exit__(*exc)

    monkeypatch.setattr(worker, "get_connection", Conn)
    worker.inspect(job_id=uuid4())
    assert seen[0] == "SET TRANSACTION READ ONLY;"
    assert not any(word in q.upper() for q in seen for word in ("UPDATE ", "INSERT ", "DELETE ", "FOR UPDATE"))


def test_dry_run_explains_blocked_jobs(database, http, storage, settings, quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    _, bare = approved_listing(database, http, storage, agent, admin, media=False)
    report = worker.inspect(job_id=bare["id"], storage=storage, settings=settings)
    assert report["would_claim"] is False
    assert report["would_cancel"][0]["job_id"] == str(bare["id"])
    assert job_row(database, bare["id"])["status"] == "queued"  # reported, not cancelled

    _, job = approved_listing(database, http, storage, agent, admin)
    walk = next(m["id"] for m in job["property_snapshot"]["media"] if m["kind"] == "walkthrough")
    storage.delete(f"walkthroughs/{walk}.mp4")
    report = worker.inspect(job_id=job["id"], storage=storage, settings=None, settings_error="not set")
    failed = {c["check"] for c in report["checks"] if not c["ok"] and c["blocking"]}
    assert failed == {"walkthrough_object_exists", "render_settings"} and report["would_claim"] is False


def test_cli_dry_run_and_targeted_once(database, http, storage, settings, fake_render, quiet_queue, monkeypatch,
                                       capsys):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    _, first = approved_listing(database, http, storage, agent, admin)
    _, job = approved_listing(database, http, storage, agent, admin)
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres@127.0.0.1:55650/leia_studio_worker_test")
    monkeypatch.setenv("STUDIO_LOGO_PATH", str(settings.logo))
    monkeypatch.setenv("LEIA_STUDIO_FONTS", str(settings.fonts_dir))
    monkeypatch.setenv("STUDIO_VOICE", "silent")
    assert worker.main(["--dry-run", "--job-id", str(job["id"])]) == 0
    assert json.loads(capsys.readouterr().out)["job"]["job_id"] == str(job["id"])
    assert job_row(database, job["id"])["status"] == "queued"
    assert worker.main(["--once", "--job-id", str(job["id"])]) == 0
    assert job_row(database, job["id"])["status"] == "awaiting_review"
    assert job_row(database, first["id"])["status"] == "queued"  # the older job was not processed
    capsys.readouterr()
    assert worker.main(["--once", "--job-id", str(job["id"])]) == 2  # nothing claimable: report, no render
    assert json.loads(capsys.readouterr().out)["would_claim"] is False
    with database() as connection:
        assert connection.execute("SELECT count(*) AS n FROM marketing_renders WHERE job_id = %s",
                                  (job["id"],)).fetchone()["n"] == 1


def test_environment_label_never_mistakes_local_for_staging(monkeypatch):
    cases = [
        ("postgresql://postgres@127.0.0.1:55650/leia_studio_demo", "", "local-demo"),
        ("postgresql://postgres@localhost/leia_marketing_test", "", "local"),
        ("postgresql://postgres@127.0.0.1/leia_studio_demo", "staging", "local-demo"),  # local wins
        ("postgresql://u@db.example.com/leia_staging", "staging", "staging"),
        ("postgresql://u@db.example.com/leia_staging", "local-demo", "unlabelled"),  # cannot claim local
        ("postgresql://u@db.example.com/leia_staging", "", "unlabelled"),
    ]
    for url, label, expected in cases:
        monkeypatch.setenv("DATABASE_URL", url)
        monkeypatch.setenv("STUDIO_ENVIRONMENT", label)
        assert studio_review.studio_environment() == expected, (url, label)


def test_environment_endpoint_is_public_and_reveals_no_host(database, http, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:secret@db.example.com/leia_staging")
    monkeypatch.setenv("STUDIO_ENVIRONMENT", "staging")
    response = http.get("/staff/marketing/studio/environment")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json()["environment"] == "staging"
    assert "example.com" not in response.text and "secret" not in response.text


# ------------------------------------------------------------------ publication safeguard

CONFIRM = {"property_is_real": True, "media_is_authentic": True, "facts_checked": True, "evidence": "site_visit"}


def verify_url(job):
    return f"/staff/marketing/jobs/{job['id']}/verification"


@pytest.fixture
def official(tmp_path):
    """Settings a real reel would use: a logo that is not a placeholder, and a voice."""
    logo = tmp_path / "official" / "leia-logo.png"
    logo.parent.mkdir()
    logo.write_bytes(b"logo")
    return worker.Settings(logo=logo, fonts_dir=tmp_path, voice="silent")


@pytest.fixture
def real_listing(database, http, storage, quiet_queue, monkeypatch):
    """A listing with nothing fictional about it, as in a real database. Returns (agent, admin, listing, job)."""
    monkeypatch.setattr(provenance, "SYNTHETIC_DATABASE", re.compile("no-such-database"))
    monkeypatch.setitem(LISTING, "title", "Sea Breeze Residency")
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    with database() as connection:
        for user, name in ((agent, "Agent One"), (admin, "Admin One")):
            connection.execute("UPDATE users SET name = %s, email = %s WHERE id = %s",
                               (name, f"{uuid4()}@leia-homes.in", user["id"]))
    created = http.post("/staff/properties", json=LISTING, headers=headers(agent)).json()
    with database() as connection:
        connection.execute("INSERT INTO property_media (id, property_id, kind, content) VALUES (%s, %s, 'cover', %s)",
                           (uuid4(), created["id"], jpeg()))
        connection.execute("""UPDATE users SET studio_phone = '+919812304567', studio_phone_verified_at = now(),
                                  studio_phone_verified_by = %s WHERE id = %s""", (admin["id"], agent["id"]))
    listing, job = _approve(database, http, agent, admin, created)
    return agent, admin, listing, job


@pytest.mark.parametrize("change", [
    {"title": "TEST Residency"}, {"title": "Palm Grove (demo2)"}, {"title": "test_listing 4"},
    {"title": "Fictional Heights"}, {"title": "Synthetic Villas"}, {"locality": "Sample Nagar"},
    {"builder_name": "Dummy Builders"}, {"project_name": "TEST Project"}, {"address": "1 Demo Street"},
    {"title": "TestProperty"}, {"title": "టెస్ట్ ఫ్లాట్"},
])
def test_fictional_words_are_recognised(change):
    facts = {"title": "Sea Breeze", "locality": "Madhurawada", "city": "Visakhapatnam", "builder_name": None}
    assert provenance.synthetic_problem({"property": facts}) is None
    assert provenance.synthetic_problem({"property": {**facts, **change}})


def test_other_fictional_signals_and_real_names():
    check = provenance.synthetic_problem
    assert check({"_test_fixture": "x"})
    for phone in ("+919876543210", "+919999999999", "+911234567890"):
        assert check({"agent": {"phone": phone}})
    assert check({"agent": {"name": "TEST Agent"}})
    for title in ("Democracy Nagar", "Contest Towers", "Testa Homes", "Greatest View", "Raj Avenue", "Testarossa Villa", "లేటెస్ట్ ఫ్లాట్", "డెమోక్రసీ నగర్"):
        assert check({"property": {"title": title}}) is None, title
    for email in ("a@example.com", "a@demo.example.com", "a@leia.test", "a@x.invalid", "a@localhost"):
        assert provenance.reserved_email(email), email
    for email in ("a@gmail.com", "a@leia-homes.in", "a@latest.com", "a@myexample.com"):
        assert not provenance.reserved_email(email), email
    for name in ("leia_studio_demo", "leia_studio_worker_test", "leia_synthetic"):
        assert provenance.SYNTHETIC_DATABASE.search(name)
    for name in ("leia", "leia_staging"):
        assert not provenance.SYNTHETIC_DATABASE.search(name)


def test_qc_is_unpublishable_unless_the_caller_clears_it():
    import inspect

    from studio_render import pipeline, qc

    assert inspect.signature(qc.run_qc).parameters["blocked"].default  # a reason, not None
    assert inspect.signature(pipeline.render_reel).parameters["blocked"].default is inspect.Parameter.empty


def test_fictional_listing_stays_internal_with_the_official_logo(database, http, storage, official, fake_render,
                                                                 quiet_queue):
    """The gap this closes: real logo + fictional listing used to be publishable."""
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    _, job, render_id = rendered_job(database, http, storage, official, agent, admin)
    assert fake_render["test_assets"] is False and fake_render["blocked"]  # only the listing blocks it
    assert render_row(database, render_id)["qc"]["publishable"] is False
    assert link(http, admin, render_id, "download").json()["filename"].startswith("INTERNAL-TEST-")
    refused = http.put(verify_url(job), json=CONFIRM, headers=headers(admin))
    assert refused.status_code == 409 and "cannot be verified" in refused.text
    with database() as connection:  # even a row written behind the API's back does not help
        connection.execute("INSERT INTO studio_listing_verifications (property_id, property_version, evidence, "
                           "verified_by) VALUES (%s, %s, 'site_visit', %s)",
                           (job["property_id"], job["property_version"], admin["id"]))
    assert http.get(verify_url(job), headers=headers(admin)).json()["verified"] is False


def test_real_listing_is_publishable_only_after_confirmation(database, http, storage, official, fake_render,
                                                             real_listing):
    agent, admin, _, job = real_listing
    claim, outcome = render_once(database, storage, official, job["id"])
    assert outcome == "awaiting_review" and fake_render["blocked"] == provenance.NOT_VERIFIED
    assert render_row(database, claim.attempt_id)["qc"]["publishable"] is False

    url = verify_url(job)
    assert http.put(url, json=CONFIRM).status_code == 401
    assert http.put(url, json=CONFIRM, headers=headers(agent)).status_code == 403
    for bad in ({**CONFIRM, "facts_checked": False}, {**CONFIRM, "evidence": "trust me"}, {}):
        assert http.put(url, json=bad, headers=headers(admin)).status_code == 422
    state = http.put(url, json=CONFIRM, headers=headers(admin))
    assert state.status_code == 200 and state.json()["verified"] is True
    assert render_row(database, claim.attempt_id)["qc"]["publishable"] is False  # the old reel keeps its banner

    version = job_row(database, job["id"])["version"]
    http.post(f"/staff/marketing/renders/{claim.attempt_id}/reject", json={"version": version, "regenerate": True},
              headers=headers(admin))
    claim, outcome = render_once(database, storage, official, job["id"])
    assert outcome == "awaiting_review" and fake_render["blocked"] is None
    opened = link(http, admin, claim.attempt_id, "download").json()
    assert opened["internal_test"] is False and opened["filename"].startswith("leia-")

    # Withdrawing the confirmation blocks approval, new links and links already issued.
    assert http.delete(url, headers=headers(admin)).json()["verified"] is False
    assert link(http, admin, claim.attempt_id).status_code == 409
    assert http.get(opened["url"]).status_code == 404
    version = job_row(database, job["id"])["version"]
    assert http.post(f"/staff/marketing/renders/{claim.attempt_id}/approve", json={"version": version},
                     headers=headers(admin)).status_code == 409
    listed = http.get(f"/staff/marketing/jobs/{job['id']}/renders", headers=headers(admin)).json()
    assert listed[0]["publishable"] is False


def test_confirmation_withdrawn_during_render_fails_the_attempt(database, http, storage, official, fake_render,
                                                                real_listing):
    _, admin, _, job = real_listing
    assert http.put(verify_url(job), json=CONFIRM, headers=headers(admin)).status_code == 200
    _, outcome = render_once(database, storage, official, job["id"], hooks={
        "before_commit": lambda: http.delete(verify_url(job), headers=headers(admin))})
    assert outcome == "failed" and "not verified" in job_row(database, job["id"])["last_error"]


def test_confirmation_needs_a_current_admin_this_version_and_the_migration(database, http, real_listing):
    _, admin, _, job = real_listing
    http.put(verify_url(job), json=CONFIRM, headers=headers(admin))

    def problem(version=job["property_version"]):
        with database() as connection, connection.cursor() as cursor:
            return provenance.publication_problem(cursor, job["property_id"], version, job["property_snapshot"])

    assert problem() is None
    assert problem(job["property_version"] + 1) == provenance.NOT_VERIFIED
    with database() as connection, connection.cursor() as cursor:  # before migration 022: nothing is verified
        cursor.execute("ALTER TABLE studio_listing_verifications RENAME TO hidden_verifications")
        assert provenance.publication_problem(cursor, job["property_id"], job["property_version"],
                                              job["property_snapshot"]) == provenance.NOT_VERIFIED
        connection.rollback()
    with database() as connection:
        connection.execute("UPDATE users SET role = 'agent' WHERE id = %s", (admin["id"],))
    assert problem() == provenance.NOT_VERIFIED


@pytest.mark.parametrize("url", [
    "postgresql://postgres@127.0.0.1:55432/leia_studio_demo",
    "postgresql://postgres@127.0.0.1:55433/leia_studio_demo",
    "postgresql://postgres@127.0.0.1/leia_studio_demo?port=55433",
    "postgresql://postgres@127.0.0.1:055433/leia_studio_demo",
    "postgresql://postgres@127.0.0.1:55650,127.0.0.1:55433/leia_studio_demo",
    "postgresql://postgres@127.0.0.1/leia_studio_demo",  # PGPORT below
    "postgresql://postgres@127.0.0.1:55650/leia_studio_demo?service=owner",
])
def test_local_runs_refuse_owner_os(monkeypatch, url):
    import studio_demo

    monkeypatch.setenv("STUDIO_STORAGE", "local")
    monkeypatch.setenv("PGPORT", "55433")
    monkeypatch.setenv("DATABASE_URL", url)
    for check in (studio_demo.check_target, lambda: worker.check_targets(False, False)):
        with pytest.raises(SystemExit, match="Refusing"):
            check()
        monkeypatch.setenv("DATABASE_URL", "postgresql://postgres@127.0.0.1:55650/leia_studio_demo")
        check()
        monkeypatch.setenv("DATABASE_URL", url)


def clean_reel(database, http, storage, official, real_listing):
    """A reel made without the banner for a confirmed listing, waiting for review."""
    _, admin, _, job = real_listing
    assert http.put(verify_url(job), json=CONFIRM, headers=headers(admin)).status_code == 200
    claim, outcome = render_once(database, storage, official, job["id"])
    assert outcome == "awaiting_review"
    return admin, job_row(database, job["id"]), claim.attempt_id


def approve(http, admin, render_id, version):
    return http.post(f"/staff/marketing/renders/{render_id}/approve", json={"version": version},
                     headers=headers(admin))


def test_repeat_approval_after_withdrawal_is_refused(database, http, storage, official, fake_render, real_listing):
    admin, job, render_id = clean_reel(database, http, storage, official, real_listing)
    assert approve(http, admin, render_id, job["version"]).status_code == 200
    again = approve(http, admin, render_id, job["version"])
    assert again.status_code == 200 and again.json()["changed"] is False
    http.delete(verify_url(job), headers=headers(admin))
    for _ in range(2):
        refused = approve(http, admin, render_id, job["version"])
        assert refused.status_code == 409 and "cannot be published" in refused.text
    http.put(verify_url(job), json=CONFIRM, headers=headers(admin))
    assert approve(http, admin, render_id, job["version"]).status_code == 200


def wait_until_blocked(database):
    """Until another session waits for a lock in this database."""
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        with database() as connection:
            if connection.execute("SELECT count(*) AS n FROM pg_stat_activity WHERE datname = current_database() "
                                  "AND wait_event_type = 'Lock'").fetchone()["n"]:
                return
        time.sleep(0.02)
    pytest.fail("No session waited for a lock")


@pytest.mark.parametrize("first", ["withdraw", "approve"])
def test_withdrawal_and_approval_are_serialised(database, http, storage, official, fake_render, real_listing,
                                                monkeypatch, first):
    """Hold the first request open inside its transaction: the second must wait, then see its result."""
    admin, job, render_id = clean_reel(database, http, storage, official, real_listing)
    inside, release, results = threading.Event(), threading.Event(), {}

    # Pause after the withdrawal was written, or after the approval passed its check.
    name = "_verification_state" if first == "withdraw" else "_approved_render"
    original = getattr(studio_review, name)

    def paused(*args):
        result = original(*args)
        if not inside.is_set():
            inside.set()
            assert release.wait(30)
        return result

    monkeypatch.setattr(studio_review, name, paused)

    def withdraw():
        results["withdraw"] = http.delete(verify_url(job), headers=headers(admin))

    def approving():
        results["approve"] = approve(http, admin, render_id, job["version"])

    order = (withdraw, approving) if first == "withdraw" else (approving, withdraw)
    threads = [threading.Thread(target=target) for target in order]
    threads[0].start()
    assert inside.wait(30)
    threads[1].start()
    try:
        wait_until_blocked(database)
    finally:
        release.set()
    for thread in threads:
        thread.join(30)
    assert results["withdraw"].status_code == 200
    status = render_row(database, render_id)["review_status"]
    if first == "withdraw":
        assert results["approve"].status_code == 409 and status == "pending_review"
    else:
        assert results["approve"].status_code == 200 and status == "approved"
    # Whoever was first, the reel cannot be used once both are done.
    assert link(http, admin, render_id, "download").status_code == 409
    assert approve(http, admin, render_id, job["version"]).status_code == 409


def test_simultaneous_withdrawal_and_approval_never_leave_a_usable_reel(database, http, storage, official,
                                                                        fake_render, real_listing):
    admin, job, render_id = clean_reel(database, http, storage, official, real_listing)
    barrier, codes = threading.Barrier(6), []

    def go(call):
        barrier.wait()
        codes.append(call().status_code)

    calls = ([lambda: http.delete(verify_url(job), headers=headers(admin))] * 2
             + [lambda: approve(http, admin, render_id, job["version"])] * 4)
    threads = [threading.Thread(target=go, args=(call,)) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert len(codes) == 6 and set(codes) <= {200, 409}  # no deadlock, no server error
    assert link(http, admin, render_id).status_code == 409
    listed = http.get(f"/staff/marketing/jobs/{job['id']}/renders", headers=headers(admin)).json()
    assert listed[0]["publishable"] is False


LEGACY = {"passed": True, "publishable": True, "checks": [], "verdict": "Automated checks passed; needs human review"}


@pytest.mark.parametrize("qc", [
    LEGACY,
    {**LEGACY, "publishable": False, "verdict": "INTERNAL TEST ONLY: silent test voice"},  # had no banner either
    {**LEGACY, "publication_block": None},
    {**LEGACY, "banner": None, "publication_block": None},
])
def test_older_reels_without_the_banner_are_never_usable(database, http, storage, official, fake_render,
                                                         real_listing, qc):
    """Made before the safeguard: refused even after the listing is confirmed, until rendered again."""
    admin, job, render_id = clean_reel(database, http, storage, official, real_listing)
    opened = link(http, admin, render_id).json()["url"]
    with database() as connection:
        connection.execute("UPDATE marketing_renders SET qc = %s WHERE id = %s", (Jsonb(qc), render_id))
    assert http.get(verify_url(job), headers=headers(admin)).json()["verified"] is True
    listed = http.get(f"/staff/marketing/jobs/{job['id']}/renders", headers=headers(admin)).json()[0]
    assert listed["publishable"] is False and "Render it again" in listed["qc_verdict"]
    assert approve(http, admin, render_id, job["version"]).status_code == 409
    assert link(http, admin, render_id, "download").status_code == 409
    assert http.get(opened).status_code == 404
    with database() as connection:  # approved before the upgrade
        connection.execute("UPDATE marketing_renders SET review_status = 'approved' WHERE id = %s", (render_id,))
    assert approve(http, admin, render_id, job["version"]).status_code == 409
    assert link(http, admin, render_id, "download").status_code == 409


def test_older_placeholder_reels_still_open_as_internal_tests(database, http, storage, settings, fake_render,
                                                              quiet_queue):
    agent, admin = make_user(database, "agent"), make_user(database, "admin")
    _, _, render_id = rendered_job(database, http, storage, settings, agent, admin)
    old = {"passed": True, "publishable": False, "checks": [],
           "verdict": "INTERNAL TEST ONLY: uses placeholder logo/footage, never publish"}
    with database() as connection:
        connection.execute("UPDATE marketing_renders SET qc = %s WHERE id = %s", (Jsonb(old), render_id))
    opened = link(http, admin, render_id, "download")
    assert opened.status_code == 200 and opened.json()["filename"].startswith("INTERNAL-TEST-")


@pytest.mark.parametrize("test_assets, blocked, voice, banner", [
    (False, "not verified", "recorded", True), (True, None, "recorded", True), (False, None, "silent", True),
    (False, None, "recorded", False),
])
def test_banner_is_composed_into_every_unpublishable_reel(tmp_path, monkeypatch, test_assets, blocked, voice, banner):
    """The real pipeline without FFmpeg: what is burned in, what is recorded, and the real QC verdict."""
    from studio_render import pipeline, placeholders, qc

    composed = {}

    def compose(script, snapshot, *, output, test_banner, **_):
        composed["banner"] = test_banner
        output.write_bytes(b"video")
        return {"test_banner": test_banner, "total_seconds": 24.0}

    monkeypatch.setattr(pipeline, "compose", compose)
    monkeypatch.setattr(qc.tools, "probe", lambda path: {"format": {"duration": "24.0"}, "streams": [
        {"codec_type": "video", "width": 1080, "height": 1920, "codec_name": "h264", "pix_fmt": "yuv420p",
         "avg_frame_rate": "30/1"}, {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000"}]})
    monkeypatch.setattr(qc, "moov_before_mdat", lambda path: True)
    monkeypatch.setattr(qc, "loudness", lambda path: (-14.0, -2.0))
    monkeypatch.setattr(qc, "frozen_and_black", lambda path: ([], []))
    provider = SimpleNamespace(name=voice, paid=False, synthesize=lambda line, out: 2.4)
    report = pipeline.render_reel(placeholders.SNAPSHOT, media_dir=tmp_path, logo=tmp_path / "logo.png",
                                  fonts_dir=tmp_path, provider=provider, run_dir=tmp_path / "run",
                                  test_assets=test_assets, blocked=blocked).report
    assert report["passed"] is True
    assert composed["banner"] is banner and report["banner"] is banner
    assert report["publishable"] is not banner and report["publication_block"] == blocked


def test_sold_listing_and_rejected_reel_are_not_listed_as_publishable(database, http, storage, official, fake_render,
                                                                      real_listing):
    admin, job, render_id = clean_reel(database, http, storage, official, real_listing)

    def listed():
        return http.get(f"/staff/marketing/jobs/{job['id']}/renders", headers=headers(admin)).json()[0]

    assert listed()["publishable"] is True
    with database() as connection:
        connection.execute("UPDATE properties SET availability = 'sold' WHERE id = %s", (job["property_id"],))
    assert listed()["publishable"] is False and "no longer" in listed()["qc_verdict"]
    state = http.get(verify_url(job), headers=headers(admin)).json()
    assert state["verified"] is False and state["can_verify"] is False
    with database() as connection:
        connection.execute("UPDATE properties SET availability = 'available' WHERE id = %s", (job["property_id"],))
        connection.execute("UPDATE marketing_renders SET review_status = 'rejected' WHERE id = %s", (render_id,))
    assert listed()["publishable"] is False


def test_confirmation_history_is_kept(database, http, real_listing):
    _, admin, _, job = real_listing
    for _ in range(2):
        assert http.put(verify_url(job), json=CONFIRM, headers=headers(admin)).status_code == 200
    http.delete(verify_url(job), headers=headers(admin))
    http.put(verify_url(job), json=CONFIRM, headers=headers(admin))
    with database() as connection:
        rows = connection.execute("SELECT revoked_at, revoked_by FROM studio_listing_verifications "
                                  "WHERE property_id = %s ORDER BY verified_at", (job["property_id"],)).fetchall()
    assert [row["revoked_at"] is None for row in rows] == [False, False, True]
    assert all(row["revoked_by"] == admin["id"] for row in rows[:2])
