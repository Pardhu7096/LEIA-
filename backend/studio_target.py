"""Keeps local Studio runs away from the Owner OS databases on the LEIA computer."""

from __future__ import annotations

import os

from psycopg import ProgrammingError
from psycopg.conninfo import conninfo_to_dict

OWNER_OS_PORTS = {55432, 55433}  # local stack and live


def refuse_owner_os(url: str) -> None:
    """Resolves the port the way libpq does: URL, ``?port=``, host lists, then PGPORT."""
    try:
        settings = conninfo_to_dict(url)
    except ProgrammingError:
        raise SystemExit("Refusing: DATABASE_URL is not a valid PostgreSQL address.") from None
    if settings.get("service") or os.getenv("PGSERVICE"):
        raise SystemExit("Refusing: name the database server in DATABASE_URL, not in a PostgreSQL service file.")
    try:
        ports = {int(port) for port in str(settings.get("port") or os.getenv("PGPORT") or "5432").split(",")}
    except ValueError:
        raise SystemExit("Refusing: give every database server in DATABASE_URL a port number.") from None
    if ports & OWNER_OS_PORTS:
        raise SystemExit("Refusing: ports 55432 and 55433 belong to Owner OS. "
                         "Use the port in docs/digital-studio/WORKFLOW.md.")
