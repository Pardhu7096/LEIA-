"""Reapply a decrypted deletion journal to a disposable, offline restore only."""

import json
import re
import sys
from datetime import datetime, timezone
from uuid import UUID

from database import get_connection


def read_entries(stream):
    for line in stream:
        if not line.strip():
            continue
        record = json.loads(line)
        digest = record["receipt_hash"]
        account_id = UUID(record["account_id"])
        completed = datetime.fromisoformat(record["completed_at"])
        if not re.fullmatch(r"[0-9a-f]{64}", digest) or completed.tzinfo is None or completed > datetime.now(timezone.utc):
            raise ValueError("Invalid deletion journal entry")
        yield digest, account_id, completed


def replay(connection, entries):
    name = connection.execute("SELECT current_database() AS name").fetchone()["name"]
    if name != "leia_restore":
        raise RuntimeError("Deletion replay requires the offline leia_restore database")

    count = 0
    for digest, account_id, completed in entries:
        existing = connection.execute(
            "SELECT account_id, completed_at FROM public.customer_deletion_audit WHERE receipt_hash = %s", (digest,)
        ).fetchone()
        user = connection.execute(
            "SELECT password_hash, role, account_deleted_at FROM public.users WHERE id = %s", (account_id,)
        ).fetchone()
        if existing:
            if (existing["account_id"] != account_id or existing["completed_at"] != completed
                    or (user and user["account_deleted_at"] is None)):
                raise RuntimeError("Restore and deletion journal disagree")
            continue
        if user and user["account_deleted_at"] is None:
            if user["role"] != "customer" or not connection.execute(
                "SELECT public.erase_customer_account(%s, %s, %s) AS erased",
                (account_id, user["password_hash"], digest),
            ).fetchone()["erased"]:
                raise RuntimeError("An active restored user could not be erased. Keep the restore offline.")
            connection.execute("UPDATE public.customer_deletion_audit SET completed_at = %s WHERE receipt_hash = %s",
                               (completed, digest))
        else:
            connection.execute("INSERT INTO public.customer_deletion_audit (receipt_hash, account_id, completed_at) VALUES (%s, %s, %s)",
                               (digest, account_id, completed))
        count += 1
    return count


if __name__ == "__main__":
    with get_connection() as db:
        result = replay(db, read_entries(sys.stdin))
    print(f"Reconciled {result} deletion journal entries")
