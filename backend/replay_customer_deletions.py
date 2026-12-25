"""Reconcile the authoritative ledger into an isolated PostgreSQL restore."""

import argparse

from database import get_connection
from deletion_ledger import LedgerError, advance, configured_ledger, local_checkpoint


def replay(connection, ledger):
    name = connection.execute("SELECT current_database() AS name").fetchone()["name"]
    if name != "leia_restore":
        raise LedgerError("Deletion replay requires the offline leia_restore database")

    events, target = ledger.pending(local_checkpoint(connection))
    for event in events:
        existing = connection.execute(
            "SELECT 1 FROM public.customer_deletion_audit WHERE receipt_hash = %s", (event.receipt,)
        ).fetchone()
        if existing:
            raise LedgerError("Deletion receipt already exists ahead of the local checkpoint")
        user = connection.execute(
            "SELECT password_hash, role, account_deleted_at FROM public.users WHERE id = %s", (event.account,)
        ).fetchone()
        if user and user["account_deleted_at"] is None:
            if user["role"] != "customer" or not connection.execute(
                "SELECT public.erase_customer_account(%s, %s, %s) AS erased",
                (event.account, user["password_hash"], event.receipt),
            ).fetchone()["erased"]:
                raise LedgerError("An active restored account could not be erased")
            # Do not reset the original 24-hour retry or audit expiry windows on recovery.
            connection.execute(
                "UPDATE public.customer_deletion_audit SET completed_at = to_timestamp(%s) WHERE receipt_hash = %s",
                (event.timestamp, event.receipt),
            )
        else:
            connection.execute(
                "INSERT INTO public.customer_deletion_audit (receipt_hash, account_id, completed_at) VALUES (%s, %s, to_timestamp(%s))",
                (event.receipt, event.account, event.timestamp),
            )
        advance(connection, event)
    if ledger.head() != target:
        raise LedgerError("Ledger changed during replay")
    return len(events)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("initialize-empty", "replay"))
    args = parser.parse_args()
    ledger = configured_ledger()
    if args.operation == "initialize-empty":
        ledger.initialize()
        print("Created the ledger genesis checkpoint")
    else:
        with get_connection() as db:
            count = replay(db, ledger)
        print(f"Reconciled {count} authenticated deletion events")
