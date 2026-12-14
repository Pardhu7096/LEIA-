r"""Seed a disposable LEIA database with SYNTHETIC rows for local Owner OS testing.

Refuses to run unless DATABASE_URL points at a loopback host and a database whose name contains
"demo" or "synthetic", and LEIA_ENV/ENV is not production. It creates the base users table if the
database is empty, applies LEIA's own tracked migrations (migrate_crm.migrate), then replaces the
property and enquiry rows with invented ones. Never point it at a real database.

Usage (from backend/):
    $env:DATABASE_URL = "postgresql://postgres@127.0.0.1:55432/leia_owner_os_demo"
    .venv\Scripts\python.exe scripts\seed_owner_os_synthetic.py

Expected summary afterwards (matches docs/owner-os-integration.md):
    properties.total 12, approved 7, approved_available 4; enquiries.today_total 5 (Asia/Kolkata day).
"""
import os
import sys
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

EXPECTED = {"total": 12, "approved": 7, "approved_available": 4, "enquiries_today": 5}


def assert_safe_target(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").strip("[]")
    name = parts.path.lstrip("/")
    if parts.scheme not in {"postgresql", "postgres"} or host not in {"127.0.0.1", "localhost", "::1"}:
        raise SystemExit("Refusing: DATABASE_URL must be postgresql:// on 127.0.0.1, localhost or ::1")
    if not any(word in name.lower() for word in ("demo", "synthetic")):
        raise SystemExit('Refusing: the database name must contain "demo" or "synthetic"')
    for var in ("LEIA_ENV", "ENV", "ENVIRONMENT"):
        if os.getenv(var, "").strip().lower() == "production":
            raise SystemExit(f"Refusing: {var} is production")
    return name


def _one(connection, sql, params=()):
    """First column of the first row, whatever row factory the LEIA connection uses."""
    row = connection.execute(sql, params).fetchone()
    return row["v"] if isinstance(row, dict) else row[0]


def main() -> int:
    url = os.getenv("DATABASE_URL", "")
    name = assert_safe_target(url)
    os.environ.setdefault("LEIA_DB_POOL_ENABLED", "false")
    import migrate_crm
    from database import get_connection

    with get_connection() as connection:
        if not _one(connection, "SELECT to_regclass('public.users') AS v"):
            # LEIA's tracked migrations start after the users table (created by the original schema).
            connection.execute("""CREATE TABLE public.users (
                id UUID PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL,
                role TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP);""")
    migrate_crm.migrate()

    agent = uuid4()
    rows = ([("approved", "available")] * 4 + [("approved", "sold")] * 2 + [("approved", "withdrawn")]
            + [("draft", "available"), ("submitted", "available"), ("submitted", "available"),
               ("rejected", "available"), ("archived", "available")])
    with get_connection() as connection:
        for table in ("property_enquiries", "property_private_details", "property_lifecycle_events",
                      "property_availability_events", "properties"):
            if _one(connection, "SELECT to_regclass(%s) AS v", (f"public.{table}",)):
                connection.execute(f"DELETE FROM public.{table}")
        connection.execute("DELETE FROM public.users WHERE email LIKE %s", ("%@synthetic.example.test",))
        connection.execute("INSERT INTO public.users (id, name, email, role) VALUES (%s, %s, %s, 'agent')",
                           (agent, "Synthetic Agent", f"{agent}@synthetic.example.test"))
        ids = []
        for i, (status, availability) in enumerate(rows, 1):
            pid = uuid4()
            ids.append(pid)
            connection.execute(
                """INSERT INTO public.properties (id, created_by, title, property_type, status, availability)
                   VALUES (%s, %s, %s, 'flat', %s, %s)""",
                (pid, agent, f"SYNTHETIC test flat {i}", status, availability))
        start = _one(connection,
                     "SELECT (date_trunc('day', now() AT TIME ZONE 'Asia/Kolkata') AT TIME ZONE 'Asia/Kolkata') AS v")
        # Five today (from IST midnight up to "now"), two yesterday. Offsets never exceed the current time.
        now = _one(connection, "SELECT now() AS v")
        span = max((now - start).total_seconds() - 60, 0)
        today = [start + timedelta(seconds=span * f) for f in (0, .2, .4, .6, .8)]
        yesterday = [start - timedelta(hours=h) for h in (2, 20)]
        for n, created in enumerate(today + yesterday, 1):
            connection.execute(
                """INSERT INTO public.property_enquiries (id, property_id, customer_name, phone, email, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (uuid4(), ids[n % 4], f"Synthetic Enquirer {n}", f"+91900000{n:04d}", f"enquirer{n}@synthetic.example.test",
                 created))
    print(f"Seeded synthetic LEIA rows into {name}. Expected summary: total {EXPECTED['total']}, approved "
          f"{EXPECTED['approved']}, approved and available {EXPECTED['approved_available']}, enquiries today "
          f"{EXPECTED['enquiries_today']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
