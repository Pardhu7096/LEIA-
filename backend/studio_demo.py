"""Seed a LOCAL, DISPOSABLE database for the Digital Studio fixture demo.

Creates two test accounts, one fictional listing with placeholder photos and a
placeholder walkthrough (in local storage), a verified test phone, and approves
the listing through the real CRM path, which queues a marketing job.

Refuses to run unless DATABASE_URL is on localhost, the database name contains
"demo", and STUDIO_STORAGE=local. Never point it at staging.

Test accounts (local demo database only; never use these anywhere else):
    admin  studio-admin@demo.example.com
    agent  studio-agent@demo.example.com
    password for both: DEMO_PASSWORD below
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

DEMO_PASSWORD = "studio-demo-local-only"


# PostgreSQL servers that belong to Owner OS on this computer (local stack and live).
OWNER_OS_PORTS = {55432, 55433}


def check_target() -> None:
    url = urlparse(os.getenv("DATABASE_URL", ""))
    if url.port in OWNER_OS_PORTS:
        raise SystemExit(f"Refusing: port {url.port} belongs to Owner OS. Use the port in docs/digital-studio/WORKFLOW.md.")
    if url.hostname not in ("localhost", "127.0.0.1", "::1") or "demo" not in (url.path or ""):
        raise SystemExit("Refusing: DATABASE_URL must be a local database whose name contains 'demo'.")
    if os.getenv("STUDIO_STORAGE", "").lower() != "local":
        raise SystemExit("Refusing: set STUDIO_STORAGE=local and STUDIO_LOCAL_STORAGE_DIR.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--assets", required=True, help="folder from `python -m studio_render test-assets`")
    parser.add_argument("--recorded-from", help="optional per-line test recordings to copy for the listing")
    parser.add_argument("--recorded-root", help="STUDIO_RECORDED_DIR used by the worker")
    args = parser.parse_args(argv)
    check_target()

    from auth import password_hasher
    from crm import transition_property
    from database import get_connection
    from migrate_crm import migrate
    from studio_render import placeholders
    from studio_storage import file_sha256, get_storage

    migrate()
    assets = Path(args.assets)
    storage = get_storage()
    users = {}
    with get_connection() as connection:
        for role, email in (("admin", "studio-admin@demo.example.com"), ("agent", "studio-agent@demo.example.com")):
            row = connection.execute(
                """INSERT INTO users (name, email, password_hash, role) VALUES (%s, %s, %s, %s)
                   ON CONFLICT (email) DO UPDATE SET role = EXCLUDED.role RETURNING id, role;""",
                (f"Demo {role}", email, password_hasher.hash(DEMO_PASSWORD), role)).fetchone()
            users[role] = {"id": row["id"], "role": row["role"]}
        facts = placeholders.SNAPSHOT["property"]
        property_id = connection.execute(
            """INSERT INTO properties (created_by, title, property_type, price, bedrooms, bathrooms, area_sqft,
                   locality, city, facing, car_parking_spaces, parking_source, project_source,
                   construction_status, gated_community, lift, amenities, security)
               VALUES (%s, 'TEST Studio Residency (demo, fictional)', 'flat', %s, %s, %s, %s, %s, %s, %s, %s,
                       %s, %s, %s, %s, %s, %s, %s) RETURNING id;""",
            (users["agent"]["id"], facts["price"], facts["bedrooms"], facts["bathrooms"], facts["area_sqft"],
             facts["locality"], facts["city"], facts["facing"], facts["car_parking_spaces"],
             facts["parking_source"], facts["project_source"], facts["construction_status"],
             facts["gated_community"], facts["lift"], facts["amenities"], facts["security"])).fetchone()["id"]
        connection.execute(
            """INSERT INTO property_private_details (property_id, listing_consent, consent_recorded_at)
               VALUES (%s, TRUE, now());""", (property_id,))
        ids = placeholders.IDS
        connection.execute("INSERT INTO property_media (id, property_id, kind, content) VALUES (%s, %s, 'cover', %s)",
                           (uuid4(), property_id, (assets / f"{ids['cover']}.jpg").read_bytes()))
        for name, room in (("photo1", "Living"), ("photo2", "Kitchen")):
            connection.execute(
                "INSERT INTO property_media (id, property_id, kind, room, content) VALUES (%s, %s, 'photo', %s, %s)",
                (uuid4(), property_id, room, (assets / f"{ids[name]}.jpg").read_bytes()))
        walk = uuid4()
        source = assets / f"{ids['walkthrough']}.mp4"
        connection.execute(
            "INSERT INTO studio_walkthroughs (id, property_id, uploaded_by, bytes) VALUES (%s, %s, %s, %s)",
            (walk, property_id, users["agent"]["id"], source.stat().st_size))
        connection.execute(
            """UPDATE users SET studio_phone = '+919876543210', studio_phone_verified_at = now(),
                   studio_phone_verified_by = %s WHERE id = %s;""", (users["admin"]["id"], users["agent"]["id"]))
        version = connection.execute("SELECT version FROM properties WHERE id = %s", (property_id,)).fetchone()["version"]
    storage.put_file(f"walkthroughs/{walk}.mp4", source, "video/mp4", file_sha256(source))

    submitted = transition_property(property_id, version, users["agent"], publish=False)
    transition_property(property_id, submitted["version"], users["admin"], publish=True)  # queues the job

    if args.recorded_from and args.recorded_root:
        target = Path(args.recorded_root) / str(property_id)
        target.mkdir(parents=True, exist_ok=True)
        for item in Path(args.recorded_from).glob("*.wav"):
            shutil.copy2(item, target / item.name)
    with get_connection() as connection:
        job = connection.execute("SELECT id, status FROM marketing_jobs WHERE property_id = %s",
                                 (property_id,)).fetchone()
    print(f"Listing {property_id} approved; marketing job {job['id']} is {job['status']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
