"""Admin "Reopen for edits": approved listing -> draft -> re-approval.

Integration tests need an empty disposable database named ``leia_reopen_test``.
"""

import os
import sys
import threading
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("JWT_SECRET", "isolated-test-secret-never-use-in-production-12345")
os.environ.setdefault("GROQ_API_KEY", "test-only-not-real")

import auth  # noqa: E402
import crm  # noqa: E402
import marketing_jobs  # noqa: E402
import migrate_crm  # noqa: E402
from auth import create_access_token  # noqa: E402
from crm import ReopenListing  # noqa: E402

ALLOWED_DATABASES = {"leia_reopen_test"}


def test_reopen_payload_is_strict():
    assert ReopenListing(version=3, reason="New photos").reason == "New photos"
    for bad in ({"version": 0, "reason": "abc"}, {"version": 3, "reason": "ab"},
                {"version": 3, "reason": "x" * 501}, {"version": 3, "reason": "ok!", "status": "approved"}):
        with pytest.raises(ValueError):
            ReopenListing(**bad)


# ------------------------------------------------------------------ setup


@pytest.fixture(scope="module")
def env():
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

    import main
    import nearby_places
    import property_media
    import public_properties
    import rate_limits

    modules = [auth, crm, marketing_jobs, migrate_crm, main, property_media, public_properties, rate_limits,
               nearby_places]
    for extra in ("studio_inputs", "ai_guard"):
        if extra in sys.modules:
            modules.append(sys.modules[extra])
    originals = [(module, module.get_connection) for module in modules if hasattr(module, "get_connection")]
    original_client = getattr(main, "client", None)
    try:
        for module, _ in originals:
            module.get_connection = connect
        main.client = SimpleNamespace()  # no external AI calls; these tests never chat
        migrate_crm.migrate()
        migrate_crm.migrate()  # tracked rerun (including 017) is harmless
        with TestClient(main.app) as http:
            yield SimpleNamespace(connect=connect, http=http, main=main)
    finally:
        for module, original in originals:
            module.get_connection = original
        main.client = original_client


def make_user(env, role):
    user = {"id": uuid4(), "name": f"Test {role}", "email": f"{uuid4()}@example.com", "role": role}
    with env.connect() as connection:
        connection.execute("INSERT INTO users (id, name, email, role) VALUES (%s, %s, %s, %s)",
                           (user["id"], user["name"], user["email"], user["role"]))
    return user


def headers(user):
    return {"Authorization": f"Bearer {create_access_token(user['id'])['access_token']}"}


def image(width, height):
    out = BytesIO()
    Image.new("RGB", (width, height), (30, 110, 80)).save(out, format="JPEG")
    return out.getvalue()


LISTING = {
    "title": "TEST Reopen Residency", "property_type": "independent_house", "facing": "southeast",
    "locality": "Vepagunta", "city": "Visakhapatnam", "price": 7500000, "area_sqft": 3000,
    "bedrooms": 3, "bathrooms": 2, "builder_name": "TEST Reopen Builders",
    "owner_name": "Private Owner", "owner_phone": "+919000000001", "agent_notes": "private note",
    "listing_consent": True,
}
SEARCH = {"location": "Vepagunta", "bedrooms": 3}


def published(env, owner, admin, title=None):
    """A listing with cover, gallery photo, panorama and walkthrough, approved by an admin."""
    http = env.http
    created = http.post("/staff/properties", json={**LISTING, "title": title or f"TEST Reopen {uuid4().hex[:8]}"},
                        headers=headers(owner))
    assert created.status_code == 201, created.text
    listing = created.json()
    path, version = f"/staff/properties/{listing['id']}", listing["version"]
    response = http.put(f"{path}/media/cover", params={"version": version}, content=image(600, 400),
                        headers=headers(owner))
    assert response.status_code == 200, response.text
    version = response.json()["version"]
    response = http.post(f"{path}/gallery", params={"version": version, "room": "Living"},
                         content=image(800, 600), headers=headers(owner))
    assert response.status_code == 201, response.text
    version = response.json()["version"]
    response = http.put(f"{path}/media/panorama", params={"version": version}, content=image(1024, 512),
                        headers=headers(owner))
    assert response.status_code == 200, response.text
    version = response.json()["version"]
    with env.connect() as connection:  # an earlier walkthrough upload (object storage is not used here)
        connection.execute("INSERT INTO studio_walkthroughs (id, property_id, uploaded_by, bytes) "
                           "VALUES (%s, %s, %s, 1000)", (uuid4(), listing["id"], owner["id"]))
    submitted = http.post(f"{path}/submit", json={"version": version}, headers=headers(owner))
    assert submitted.status_code == 200, submitted.text
    approved = http.post(f"{path}/approve", json={"version": submitted.json()["version"]}, headers=headers(admin))
    assert approved.status_code == 200, approved.text
    return approved.json()


def reopen(env, user, listing, reason="Add new photos and walkthrough", version=None):
    return env.http.post(f"/staff/properties/{listing['id']}/reopen",
                         json={"version": version or listing["version"], "reason": reason}, headers=headers(user))


def snapshot(env, property_id):
    with env.connect() as connection:
        q = lambda sql: connection.execute(sql, (property_id,)).fetchall()  # noqa: E731
        return {
            "media": q("SELECT id, kind, room, is_gallery_cover, md5(content) AS digest FROM property_media "
                       "WHERE property_id = %s ORDER BY id"),
            "walkthroughs": q("SELECT id, bytes FROM studio_walkthroughs WHERE property_id = %s"),
            "private": q("SELECT owner_name, owner_phone, listing_consent, agent_notes "
                         "FROM property_private_details WHERE property_id = %s"),
            "facts": q("SELECT id, created_by, builder_id, title, price, bedrooms, area_sqft, facing, locality "
                       "FROM properties WHERE id = %s"),
        }


def jobs(env, property_id):
    with env.connect() as connection:
        return connection.execute("SELECT id, status, property_version FROM marketing_jobs WHERE property_id = %s "
                                  "ORDER BY created_at, id", (property_id,)).fetchall()


def public_views(env, listing):
    """Every customer-facing way to reach a listing: (search ids, gallery, media, panoramas, AI title match)."""
    http, main = env.http, env.main
    found = http.get("/properties", params=SEARCH)
    assert found.status_code == 200, found.text
    ids = {item["id"] for item in found.json()["properties"]}
    with env.connect() as connection:
        media_id = connection.execute("SELECT id FROM property_media WHERE property_id = %s AND kind = 'cover'",
                                      (listing["id"],)).fetchone()["id"]
        tour_id = connection.execute("SELECT id FROM property_media WHERE property_id = %s AND kind = 'panorama'",
                                     (listing["id"],)).fetchone()["id"]
        named = main.named_listing_matches(connection.cursor(), f"tell me about {listing['title'].lower()} please")
    return {
        "search": listing["id"] in ids,
        "gallery": http.get(f"/properties/{listing['id']}/gallery").status_code,
        "media": http.get(f"/property-media/{media_id}").status_code,
        "tour": http.get(f"/property-media/{tour_id}/tour").status_code,
        "room_tours": http.get(f"/properties/{listing['id']}/panoramas").json(),
        "ai_name_match": any(str(row["id"]) == listing["id"] for row in named),
    }


# ------------------------------------------------------------------ tests


def test_only_admins_can_reopen(env):
    owner, other, admin = make_user(env, "agent"), make_user(env, "agent"), make_user(env, "admin")
    customer = make_user(env, "customer")
    listing = published(env, owner, admin)
    path = f"/staff/properties/{listing['id']}/reopen"
    body = {"version": listing["version"], "reason": "Add new photos"}
    assert env.http.post(path, json=body).status_code == 401
    for user in (owner, other, customer):
        assert env.http.post(path, json=body, headers=headers(user)).status_code == 403
    assert jobs(env, listing["id"])[0]["status"] == "queued"
    with env.connect() as connection:
        row = connection.execute("SELECT status, version FROM properties WHERE id = %s", (listing["id"],)).fetchone()
        assert row == {"status": "approved", "version": listing["version"]}
        assert connection.execute("SELECT count(*) AS n FROM property_lifecycle_events WHERE property_id = %s",
                                  (listing["id"],)).fetchone()["n"] == 0


def test_reopen_preserves_everything_and_hides_listing(env):
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    listing = published(env, owner, admin)
    before = snapshot(env, listing["id"])
    assert public_views(env, listing) == {"search": True, "gallery": 200, "media": 200, "tour": 200,
                                          "room_tours": [], "ai_name_match": True}

    response = reopen(env, admin, listing, reason="  Add   new photos and walkthrough ")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    draft = response.json()
    assert draft["id"] == listing["id"] and draft["status"] == "draft"
    assert draft["version"] == listing["version"] + 1
    assert draft["builder_name"] == LISTING["builder_name"] and draft["created_by"] == str(owner["id"])
    assert draft["owner_phone"] == LISTING["owner_phone"] and draft["listing_consent"] is True
    assert snapshot(env, listing["id"]) == before  # media, walkthrough, panorama, private details, facts

    with env.connect() as connection:
        event = connection.execute("SELECT * FROM property_lifecycle_events WHERE property_id = %s",
                                   (listing["id"],)).fetchone()
    assert event["action"] == "reopened" and event["actor_id"] == admin["id"]
    assert (event["from_status"], event["to_status"]) == ("approved", "draft")
    assert (event["from_version"], event["to_version"]) == (listing["version"], draft["version"])
    assert event["reason"] == "Add new photos and walkthrough" and event["created_at"] is not None

    assert public_views(env, listing) == {"search": False, "gallery": 404, "media": 404, "tour": 404,
                                          "room_tours": [], "ai_name_match": False}
    staff = env.http.get(f"/staff/properties/{listing['id']}/gallery", headers=headers(owner))
    assert staff.status_code == 200 and len(staff.json()) >= 1  # staff still see the photos


def test_reopen_cancels_stale_marketing_jobs(env):
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    for status in ("queued", "awaiting_review", "approved"):
        listing = published(env, owner, admin)
        job = jobs(env, listing["id"])[0]
        with env.connect() as connection:  # test-only: put the job in each reviewable state
            connection.execute("UPDATE marketing_jobs SET status = %s WHERE id = %s", (status, job["id"]))
        assert reopen(env, admin, listing).status_code == 200
        assert jobs(env, listing["id"])[0]["status"] == "cancelled"
        with env.connect() as connection:
            last = connection.execute(
                "SELECT from_status, to_status, actor_id, reason FROM marketing_job_transitions "
                "WHERE job_id = %s ORDER BY created_at DESC, id DESC LIMIT 1", (job["id"],)).fetchone()
        assert last == {"from_status": status, "to_status": "cancelled", "actor_id": admin["id"],
                        "reason": "Listing reopened for edits"}


def test_repeat_stale_and_invalid_requests(env):
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    listing = published(env, owner, admin)
    assert reopen(env, admin, listing, version=listing["version"] - 1).status_code == 409  # stale version
    assert reopen(env, admin, listing, reason="  a ").status_code == 422
    assert env.http.post(f"/staff/properties/{uuid4()}/reopen", json={"version": 1, "reason": "Fix photos"},
                         headers=headers(admin)).status_code == 404
    first = reopen(env, admin, listing)
    again = reopen(env, admin, listing)  # double tap / retry after a timeout
    assert first.status_code == again.status_code == 200
    assert again.json()["version"] == first.json()["version"]
    with env.connect() as connection:
        assert connection.execute("SELECT count(*) AS n FROM property_lifecycle_events WHERE property_id = %s",
                                  (listing["id"],)).fetchone()["n"] == 1

    edited = env.http.put(f"/staff/properties/{listing['id']}",
                          json={**LISTING, "title": listing["title"], "version": first.json()["version"]},
                          headers=headers(owner))
    assert edited.status_code == 200, edited.text
    assert reopen(env, admin, listing).status_code == 409  # the old request no longer describes the draft

    created = env.http.post("/staff/properties", json={**LISTING, "title": "TEST never approved"},
                            headers=headers(owner)).json()
    assert reopen(env, admin, created).status_code == 409  # drafts were never approved
    submitted = env.http.post(f"/staff/properties/{created['id']}/submit", json={"version": created["version"]},
                              headers=headers(owner)).json()
    assert reopen(env, admin, submitted).status_code == 409  # awaiting review, not approved


def test_concurrent_reopen_changes_the_listing_once(env):
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    listing = published(env, owner, admin)
    results, barrier = [], threading.Barrier(5)

    def run():
        barrier.wait()
        try:
            results.append(crm.reopen_property(listing["id"], listing["version"], "Concurrent reopen", admin)["version"])
        except HTTPException as error:
            results.append(error.status_code)

    threads = [threading.Thread(target=run) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [listing["version"] + 1] * 5  # one change, the rest are idempotent replays
    with env.connect() as connection:
        assert connection.execute("SELECT count(*) AS n FROM property_lifecycle_events WHERE property_id = %s",
                                  (listing["id"],)).fetchone()["n"] == 1


def test_reopen_and_approve_race_is_serialised(env):
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    listing = published(env, owner, admin)
    draft = reopen(env, admin, listing).json()
    submitted = env.http.post(f"/staff/properties/{listing['id']}/submit", json={"version": draft["version"]},
                              headers=headers(owner)).json()
    outcomes = []
    barrier = threading.Barrier(2)

    def approve():
        barrier.wait()
        try:
            crm.transition_property(listing["id"], submitted["version"], admin, publish=True)
            outcomes.append("approved")
        except HTTPException as error:
            outcomes.append(error.status_code)

    def reopen_old():
        barrier.wait()
        try:
            crm.reopen_property(listing["id"], listing["version"], "Late duplicate", admin)
            outcomes.append("reopened")
        except HTTPException as error:
            outcomes.append(error.status_code)

    threads = [threading.Thread(target=approve), threading.Thread(target=reopen_old)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(map(str, outcomes)) == ["409", "approved"]  # the stale reopen never undoes the approval
    with env.connect() as connection:
        assert connection.execute("SELECT status FROM properties WHERE id = %s",
                                  (listing["id"],)).fetchone()["status"] == "approved"


def test_agent_edits_reopened_draft_and_reapproval_creates_one_fresh_job(env):
    owner, other, admin = make_user(env, "agent"), make_user(env, "agent"), make_user(env, "admin")
    listing = published(env, owner, admin)
    old_job = jobs(env, listing["id"])[0]
    draft = reopen(env, admin, listing).json()
    path = f"/staff/properties/{listing['id']}"

    assert env.http.post(f"{path}/gallery", params={"version": draft["version"], "room": "Kitchen"},
                         content=image(800, 600), headers=headers(other)).status_code == 404
    added = env.http.post(f"{path}/gallery", params={"version": draft["version"], "room": "Kitchen"},
                          content=image(800, 600), headers=headers(owner))
    assert added.status_code == 201, added.text
    edited = env.http.put(path, json={**LISTING, "title": listing["title"], "price": 7900000,
                                      "version": added.json()["version"]}, headers=headers(owner))
    assert edited.status_code == 200, edited.text
    assert env.http.put(path, json={**LISTING, "title": listing["title"], "version": draft["version"]},
                        headers=headers(owner)).status_code == 409  # stale editor tab

    submitted = env.http.post(f"{path}/submit", json={"version": edited.json()["version"]}, headers=headers(owner))
    assert submitted.status_code == 200, submitted.text
    approved = env.http.post(f"{path}/approve", json={"version": submitted.json()["version"]},
                             headers=headers(admin))
    assert approved.status_code == 200, approved.text
    again = env.http.post(f"{path}/approve", json={"version": submitted.json()["version"]}, headers=headers(admin))
    assert again.status_code == 409  # repeated approval cannot create a second job

    all_jobs = jobs(env, listing["id"])
    assert [job["status"] for job in all_jobs] == ["cancelled", "queued"]
    assert all_jobs[0]["id"] == old_job["id"]
    assert all_jobs[1]["property_version"] == approved.json()["version"]
    with env.connect() as connection:
        snap = connection.execute("SELECT property_snapshot FROM marketing_jobs WHERE id = %s",
                                  (all_jobs[1]["id"],)).fetchone()["property_snapshot"]
        assert marketing_jobs.reconcile(connection) == 0  # nothing missing: no extra job
    assert snap["property"]["price"] == 7900000
    assert sum(1 for item in snap["media"] if item["kind"] == "photo") == 2
    assert any(item["kind"] == "walkthrough" for item in snap["media"])
    assert public_views(env, listing)["search"] is True


def test_price_update_needs_reopen_and_reapproval(env):
    """The existing price workflow edits drafts only; reopen is how an approved price changes."""
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    listing = published(env, owner, admin)
    path = f"/staff/properties/{listing['id']}"
    direct = env.http.put(path, json={**LISTING, "title": listing["title"], "price": 7200000,
                                      "version": listing["version"]}, headers=headers(owner))
    assert direct.status_code == 409 and "Only draft" in direct.json()["detail"]  # unchanged behaviour
    assert env.http.put(path, json={**LISTING, "availability": "sold", "version": listing["version"]},
                        headers=headers(owner)).status_code == 422  # availability is not editable via the CRM

    draft = reopen(env, admin, listing, reason="Owner revised the price").json()
    changed = env.http.put(path, json={**LISTING, "title": listing["title"], "price": 7200000,
                                       "version": draft["version"]}, headers=headers(owner))
    assert changed.status_code == 200, changed.text
    assert public_views(env, listing)["search"] is False  # the new price is not public until approved
    submitted = env.http.post(f"{path}/submit", json={"version": changed.json()["version"]}, headers=headers(owner))
    approved = env.http.post(f"{path}/approve", json={"version": submitted.json()["version"]},
                             headers=headers(admin))
    assert approved.status_code == 200, approved.text
    found = env.http.get("/properties", params=SEARCH).json()["properties"]
    assert next(item for item in found if item["id"] == listing["id"])["price"] == 7200000


def test_enquiry_history_survives_reopen_when_web_migration_is_present(env):
    with env.connect() as connection:
        if connection.execute("SELECT to_regclass('public.property_enquiries') AS t").fetchone()["t"] is None:
            pytest.skip("property_enquiries (LEIA Web migration 015) is not on this branch")
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    listing = published(env, owner, admin)
    with env.connect() as connection:
        connection.execute("INSERT INTO property_enquiries (id, property_id, customer_name, phone) "
                           "VALUES (%s, %s, 'Test Buyer', '+919000000002')", (uuid4(), listing["id"]))
    assert reopen(env, admin, listing).status_code == 200
    with env.connect() as connection:
        assert connection.execute("SELECT count(*) AS n FROM property_enquiries WHERE property_id = %s",
                                  (listing["id"],)).fetchone()["n"] == 1


# ------------------------------------------------------------------ availability (migration 018)


def set_availability(env, user, listing, availability, version=None, reason="Owner confirmed the sale"):
    return env.http.post(f"/staff/properties/{listing['id']}/availability",
                         json={"version": version or listing["version"], "availability": availability,
                               "reason": reason}, headers=headers(user))


def test_only_admins_change_availability(env):
    owner, other, admin = make_user(env, "agent"), make_user(env, "agent"), make_user(env, "admin")
    customer = make_user(env, "customer")
    listing = published(env, owner, admin)
    path = f"/staff/properties/{listing['id']}/availability"
    body = {"version": listing["version"], "availability": "sold", "reason": "Owner sold it"}
    assert env.http.post(path, json=body).status_code == 401
    for user in (owner, other, customer):
        assert env.http.post(path, json=body, headers=headers(user)).status_code == 403
    for bad in ({**body, "availability": "reserved"}, {**body, "reason": "x"}, {**body, "status": "draft"}):
        assert env.http.post(path, json=bad, headers=headers(admin)).status_code == 422
    with env.connect() as connection:
        assert connection.execute("SELECT availability, version FROM properties WHERE id = %s",
                                  (listing["id"],)).fetchone() == {"availability": "available",
                                                                    "version": listing["version"]}


def test_mark_sold_hides_listing_and_relist_creates_one_fresh_job(env):
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    listing = published(env, owner, admin)
    before = snapshot(env, listing["id"])
    old_job = jobs(env, listing["id"])[0]

    sold = set_availability(env, admin, listing, "sold", reason="  Owner   sold the house ")
    assert sold.status_code == 200, sold.text
    assert sold.json()["status"] == "approved" and sold.json()["availability"] == "sold"
    assert sold.json()["version"] == listing["version"] + 1
    after = snapshot(env, listing["id"])
    assert after["media"] == before["media"] and after["walkthroughs"] == before["walkthroughs"]
    assert after["private"] == before["private"]
    assert public_views(env, listing) == {"search": False, "gallery": 404, "media": 404, "tour": 404,
                                          "room_tours": [], "ai_name_match": False}
    assert [job["status"] for job in jobs(env, listing["id"])] == ["cancelled"]
    with env.connect() as connection:
        event = connection.execute(
            "SELECT * FROM property_lifecycle_events WHERE property_id = %s AND action = 'availability_changed'",
            (listing["id"],)).fetchone()
    assert (event["from_availability"], event["to_availability"]) == ("available", "sold")
    assert (event["from_status"], event["to_status"]) == ("approved", "approved")
    assert event["actor_id"] == admin["id"] and event["reason"] == "Owner sold the house"

    relisted = set_availability(env, admin, sold.json(), "available", reason="Sale fell through")
    assert relisted.status_code == 200, relisted.text
    assert public_views(env, listing)["search"] is True
    all_jobs = jobs(env, listing["id"])
    assert [job["status"] for job in all_jobs] == ["cancelled", "queued"]
    assert all_jobs[0]["id"] == old_job["id"]
    assert all_jobs[1]["property_version"] == relisted.json()["version"]
    with env.connect() as connection:
        assert marketing_jobs.reconcile(connection) == 0


def test_withdrawn_draft_cannot_be_submitted_until_available(env):
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    listing = published(env, owner, admin)
    draft = reopen(env, admin, listing).json()
    withdrawn = set_availability(env, admin, draft, "withdrawn", reason="Owner paused the sale")
    assert withdrawn.status_code == 200, withdrawn.text
    path = f"/staff/properties/{listing['id']}"
    blocked = env.http.post(f"{path}/submit", json={"version": withdrawn.json()["version"]}, headers=headers(owner))
    assert blocked.status_code == 422 and "available status" in blocked.json()["detail"]
    back = set_availability(env, admin, withdrawn.json(), "available", reason="Owner resumed the sale")
    assert back.status_code == 200
    assert jobs(env, listing["id"])[-1]["status"] == "cancelled"  # drafts never get a job from relisting
    submitted = env.http.post(f"{path}/submit", json={"version": back.json()["version"]}, headers=headers(owner))
    assert submitted.status_code == 200, submitted.text
    assert set_availability(env, admin, submitted.json(), "sold").status_code == 409  # awaiting review


def test_availability_repeats_and_stale_versions(env):
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    listing = published(env, owner, admin)
    assert set_availability(env, admin, listing, "available").status_code == 409  # already available
    assert set_availability(env, admin, listing, "sold", version=listing["version"] - 1).status_code == 409
    first = set_availability(env, admin, listing, "sold")
    again = set_availability(env, admin, listing, "sold")  # double tap
    assert first.status_code == again.status_code == 200
    assert again.json()["version"] == first.json()["version"]
    assert set_availability(env, admin, listing, "withdrawn").status_code == 409  # stale after the change
    with env.connect() as connection:
        assert connection.execute(
            "SELECT count(*) AS n FROM property_lifecycle_events WHERE property_id = %s "
            "AND action = 'availability_changed'", (listing["id"],)).fetchone()["n"] == 1


def test_concurrent_availability_changes_apply_once(env):
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    listing = published(env, owner, admin)
    results, barrier = [], threading.Barrier(5)

    def run(target):
        barrier.wait()
        try:
            changed = crm.change_availability(listing["id"], listing["version"], target, "Race", admin)
            results.append(changed["availability"])
        except HTTPException as error:
            results.append(error.status_code)

    targets = ("sold", "sold", "sold", "withdrawn", "withdrawn")
    threads = [threading.Thread(target=run, args=(target,)) for target in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    with env.connect() as connection:
        row = connection.execute("SELECT availability, version FROM properties WHERE id = %s",
                                 (listing["id"],)).fetchone()
        events = connection.execute("SELECT count(*) AS n FROM property_lifecycle_events WHERE property_id = %s "
                                    "AND action = 'availability_changed'", (listing["id"],)).fetchone()["n"]
    assert row["version"] == listing["version"] + 1 and events == 1  # exactly one change won
    loser = "withdrawn" if row["availability"] == "sold" else "sold"
    assert loser not in results and 409 in results  # the other target was refused, never applied


def test_relist_never_blocked_by_marketing(env, monkeypatch):
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    listing = published(env, owner, admin)
    sold = set_availability(env, admin, listing, "sold").json()
    monkeypatch.setenv("MARKETING_JOBS_ENABLED", "false")
    relisted = set_availability(env, admin, sold, "available", reason="Back on the market")
    assert relisted.status_code == 200 and relisted.json()["availability"] == "available"
    assert [job["status"] for job in jobs(env, listing["id"])] == ["cancelled"]  # reconcile backfills later
    monkeypatch.delenv("MARKETING_JOBS_ENABLED")
    with env.connect() as connection:
        assert marketing_jobs.reconcile(connection) >= 1


# ------------------------------------------------------------------ return a submitted listing to draft (021)


def submitted_listing(env, owner):
    draft = env.http.post("/staff/properties", json={**LISTING, "title": f"TEST Return {uuid4().hex[:8]}"},
                          headers=headers(owner)).json()
    sent = env.http.post(f"/staff/properties/{draft['id']}/submit", json={"version": draft["version"]},
                         headers=headers(owner))
    assert sent.status_code == 200, sent.text
    return sent.json()


def send_back(env, user, listing, reason="Price does not match the document", version=None):
    return env.http.post(f"/staff/properties/{listing['id']}/return-to-draft",
                         json={"version": version or listing["version"], "reason": reason},
                         headers=headers(user) if user else None)


def events(env, property_id):
    with env.connect() as connection:
        return connection.execute("SELECT * FROM property_lifecycle_events WHERE property_id = %s "
                                  "ORDER BY to_version", (property_id,)).fetchall()


def test_only_admins_can_return_a_listing(env):
    owner = make_user(env, "agent")
    listing = submitted_listing(env, owner)
    assert send_back(env, None, listing).status_code == 401
    for role in ("agent", "customer"):
        assert send_back(env, make_user(env, role), listing).status_code == 403
    assert send_back(env, owner, listing).status_code == 403  # not even the listing's own agent
    assert events(env, listing["id"]) == []
    assert env.http.get(f"/staff/properties/{listing['id']}", headers=headers(owner)).json()["status"] == "submitted"


def test_return_edit_resubmit_and_approve(env):
    """The audit's failing scenario: a submitted listing with a wrong price, never published."""
    http, owner, other, admin = env.http, *(make_user(env, r) for r in ("agent", "agent", "admin"))
    listing = submitted_listing(env, owner)
    path = f"/staff/properties/{listing['id']}"
    before = snapshot(env, listing["id"])

    returned = send_back(env, admin, listing, reason="  Price does   not match the document ")
    assert returned.status_code == 200, returned.text
    draft = returned.json()
    assert (draft["status"], draft["version"]) == ("draft", listing["version"] + 1)
    assert draft["created_by"] == str(owner["id"]) and returned.headers["cache-control"] == "no-store"
    assert snapshot(env, listing["id"]) == before
    event, = events(env, listing["id"])
    assert (event["action"], event["from_status"], event["to_status"]) == ("returned", "submitted", "draft")
    assert (event["from_version"], event["to_version"]) == (listing["version"], draft["version"])
    assert event["actor_id"] == admin["id"] and event["reason"] == "Price does not match the document"

    # The agent sees why, in the list and in the draft. Other agents see nothing.
    mine = next(p for p in http.get("/staff/properties", headers=headers(owner)).json() if p["id"] == listing["id"])
    assert mine["correction_reason"] == "Price does not match the document"
    assert http.get(path, headers=headers(owner)).json()["correction_reason"] == mine["correction_reason"]
    assert http.get(path, headers=headers(other)).status_code == 404
    assert http.get(f"/properties/{listing['id']}").status_code == 404

    edited = http.put(path, json={**LISTING, "price": 7100000, "version": draft["version"],
                                  "correction_reason": "an agent cannot rewrite this"}, headers=headers(owner))
    assert edited.status_code == 200, edited.text
    assert edited.json()["correction_reason"] == "Price does not match the document"  # until resubmitted
    again = http.post(f"{path}/submit", json={"version": edited.json()["version"]}, headers=headers(owner))
    assert again.status_code == 200 and again.json()["correction_reason"] is None

    # A second round keeps both reasons in the audit trail.
    second = send_back(env, admin, again.json(), reason="Add the road-facing photo").json()
    assert second["correction_reason"] == "Add the road-facing photo"
    final = http.post(f"{path}/submit", json={"version": second["version"]}, headers=headers(owner)).json()
    approved = http.post(f"{path}/approve", json={"version": final["version"]}, headers=headers(admin))
    assert approved.status_code == 200, approved.text
    assert http.get(f"/properties/{listing['id']}").json()["price"] == 7100000
    assert [e["reason"] for e in events(env, listing["id"])] == ["Price does not match the document",
                                                                "Add the road-facing photo"]
    # An unrelated reopen later does not bring back the old correction reason.
    assert reopen(env, admin, approved.json()).json()["correction_reason"] is None


def test_correction_reason_never_reaches_customers(env):
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    listing = submitted_listing(env, owner)
    draft = send_back(env, admin, listing, reason="PRIVATE correction words").json()
    path = f"/staff/properties/{listing['id']}"
    sent = env.http.post(f"{path}/submit", json={"version": draft["version"]}, headers=headers(owner)).json()
    assert env.http.post(f"{path}/approve", json={"version": sent["version"]}, headers=headers(admin)).status_code == 200
    public = env.http.get(f"/properties/{listing['id']}").text + env.http.get("/properties", params=SEARCH).text
    assert listing["id"] in public and "PRIVATE" not in public and "correction" not in public


def test_return_refuses_bad_stale_and_wrong_state_requests(env):
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    listing = submitted_listing(env, owner)
    for reason in ("", "ab", "  a  ", "x" * 501):
        assert send_back(env, admin, listing, reason=reason).status_code == 422
    assert env.http.post(f"/staff/properties/{listing['id']}/return-to-draft", json={"version": listing["version"]},
                         headers=headers(admin)).status_code == 422  # a reason is required
    assert send_back(env, admin, listing, version=listing["version"] + 1).status_code == 409
    assert send_back(env, admin, {"id": uuid4(), "version": 1}).status_code == 404
    first, again = send_back(env, admin, listing), send_back(env, admin, listing)  # double tap
    assert first.status_code == again.status_code == 200
    assert first.json()["version"] == again.json()["version"] and len(events(env, listing["id"])) == 1
    draft = env.http.post("/staff/properties", json=LISTING, headers=headers(owner)).json()
    assert send_back(env, admin, draft).status_code == 409  # never submitted
    assert send_back(env, admin, published(env, owner, admin)).status_code == 409  # published: use reopen


def test_return_and_approve_race_has_one_winner(env):
    owner, admin = make_user(env, "agent"), make_user(env, "admin")
    for _ in range(5):
        listing, outcomes, barrier = submitted_listing(env, owner), [], threading.Barrier(2)

        def run(action):
            barrier.wait()
            try:
                outcomes.append(action()["status"])
            except HTTPException as error:
                outcomes.append(error.status_code)

        threads = [threading.Thread(target=run, args=(action,)) for action in (
            lambda: crm.return_property(listing["id"], listing["version"], "Fix the price", admin),
            lambda: crm.transition_property(listing["id"], listing["version"], admin, publish=True))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert sorted(map(str, outcomes)) in (["409", "approved"], ["409", "draft"])
