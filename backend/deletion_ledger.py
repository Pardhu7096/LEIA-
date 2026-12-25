"""Authoritative, authenticated deletion journal outside the PostgreSQL host."""

import hashlib
import hmac
import json
import os
import re
import time
from dataclasses import dataclass
from functools import lru_cache
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

GENESIS = (0, "0" * 64)
RETENTION_SECONDS = 35 * 86400
MAX_RECOVERY_EVENTS = 100_000
DIGEST = re.compile(r"[0-9a-f]{64}")


class LedgerError(RuntimeError):
    """The release cannot establish deletion durability or coverage."""


@dataclass(frozen=True)
class Event:
    sequence: int
    previous: str
    account: UUID
    receipt: str
    timestamp: int
    digest: str

    @property
    def checkpoint(self):
        return self.sequence, self.digest


def required():
    return os.getenv("LEIA_DELETION_LEDGER_REQUIRED", "false") == "true"


def text(value):
    return {"S": value}


def number(value):
    return {"N": str(value)}


def local_checkpoint(connection):
    row = connection.execute(
        "SELECT sequence, digest, legacy_unverified FROM public.customer_deletion_checkpoint FOR UPDATE"
    ).fetchone()
    if row is None or row["legacy_unverified"]:
        raise LedgerError("Missing checkpoint or unverified historical deletions")
    return row["sequence"], row["digest"]


def advance(connection, event):
    changed = connection.execute(
        """UPDATE public.customer_deletion_checkpoint SET sequence = %s, digest = %s
           WHERE singleton AND sequence = %s AND digest = %s""",
        (event.sequence, event.digest, event.sequence - 1, event.previous),
    )
    if changed.rowcount != 1:
        raise LedgerError("Local deletion checkpoint changed")


class Ledger:
    def __init__(self, client, table, stream, key):
        self.client = client
        self.table = table
        self.stream = str(UUID(stream))
        self.key = key
        if not table or len(key) < 32:
            raise LedgerError("Invalid ledger configuration")

    def sign(self, kind, *fields):
        payload = json.dumps([self.stream, kind, *fields], separators=(",", ":")).encode()
        return hmac.new(self.key, payload, hashlib.sha256).hexdigest()

    def item_key(self, kind, index):
        return {"stream": text(f"{kind}#{self.stream}"), "idx": number(index)}

    def read(self, kind, index):
        try:
            return self.client.get_item(TableName=self.table, Key=self.item_key(kind, index),
                                        ConsistentRead=True)["Item"]
        except (BotoCoreError, ClientError, KeyError):
            raise LedgerError("Ledger record unavailable") from None

    def head(self):
        item = self.read("head", 0)
        try:
            sequence = int(item["sequence"]["N"])
            digest = item["digest"]["S"]
            signature = item["signature"]["S"]
            if (sequence < 0 or not DIGEST.fullmatch(digest)
                    or (sequence == 0 and (sequence, digest) != GENESIS)
                    or not hmac.compare_digest(signature, self.sign("head", sequence, digest))):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise LedgerError("Invalid ledger head") from None
        return sequence, digest

    def initialize(self):
        sequence, digest = GENESIS
        try:
            self.client.put_item(
                TableName=self.table, ConditionExpression="attribute_not_exists(idx)",
                Item={**self.item_key("head", 0), "sequence": number(sequence), "digest": text(digest),
                      "signature": text(self.sign("head", sequence, digest))},
            )
        except (BotoCoreError, ClientError):
            raise LedgerError("Could not initialize ledger") from None

    def event(self, sequence):
        item = self.read("event", sequence)
        try:
            previous = item["previous"]["S"]
            account = UUID(item["account"]["S"])
            receipt = item["receipt"]["S"]
            timestamp = int(item["created"]["N"])
            digest = item["digest"]["S"]
            if (any(not DIGEST.fullmatch(value) for value in (previous, receipt, digest))
                    or not 0 < timestamp <= int(time.time()) + 60
                    or int(item["expires_at"]["N"]) != timestamp + RETENTION_SECONDS
                    or not hmac.compare_digest(digest, self.sign("event", sequence, previous,
                                                                 str(account), receipt, timestamp))):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise LedgerError("Invalid deletion event") from None
        return Event(sequence, previous, account, receipt, timestamp, digest)

    def pending(self, local):
        target = self.head()
        if not 0 <= target[0] - local[0] <= MAX_RECOVERY_EVENTS:
            raise LedgerError("Stale ledger or unsupported recovery window")
        events = []
        receipts = set()
        checkpoint = local
        for sequence in range(local[0] + 1, target[0] + 1):
            event = self.event(sequence)
            if event.previous != checkpoint[1] or event.receipt in receipts:
                raise LedgerError("Broken deletion event chain")
            receipts.add(event.receipt)
            events.append(event)
            checkpoint = event.checkpoint
        if checkpoint != target or self.head() != target:
            raise LedgerError("Ledger coverage is inconsistent or changed during recovery")
        return events, target

    def record(self, local, account, receipt):
        target = self.head()
        if target != local:
            # A remote transaction can succeed just before the local commit is interrupted.
            if target[0] != local[0] + 1:
                raise LedgerError("Off-site deletions must be reconciled before accepting another")
            events, _ = self.pending(local)
            if len(events) == 1 and (events[0].account, events[0].receipt) == (account, receipt):
                return events[0]
            raise LedgerError("Off-site deletions must be reconciled before accepting another")

        sequence, previous = local[0] + 1, local[1]
        timestamp = int(time.time())
        digest = self.sign("event", sequence, previous, str(account), receipt, timestamp)
        try:
            self.client.transact_write_items(TransactItems=[
                {"Put": {"TableName": self.table, "ConditionExpression": "attribute_not_exists(idx)",
                         "Item": {**self.item_key("event", sequence), "previous": text(previous),
                                  "account": text(str(account)), "receipt": text(receipt), "created": number(timestamp),
                                  "expires_at": number(timestamp + RETENTION_SECONDS), "digest": text(digest)}}},
                {"Update": {"TableName": self.table, "Key": self.item_key("head", 0),
                            "ConditionExpression": "#sequence = :old AND #digest = :previous AND #signature = :old_sig",
                            "UpdateExpression": "SET #sequence = :new, #digest = :digest, #signature = :signature",
                            "ExpressionAttributeNames": {"#sequence": "sequence", "#digest": "digest", "#signature": "signature"},
                            "ExpressionAttributeValues": {":old": number(local[0]), ":previous": text(previous),
                                                          ":old_sig": text(self.sign("head", *local)),
                                                          ":new": number(sequence), ":digest": text(digest),
                                                          ":signature": text(self.sign("head", sequence, digest))}}},
            ])
        except (BotoCoreError, ClientError):
            raise LedgerError("Durable deletion transaction did not confirm") from None
        return Event(sequence, previous, account, receipt, timestamp, digest)


@lru_cache(maxsize=1)
def configured_ledger():
    try:
        endpoint = None
        if os.getenv("LEIA_SYNTHETIC_CI") == "1":
            endpoint = os.getenv("LEIA_DELETION_TEST_ENDPOINT")
        client = boto3.client("dynamodb", region_name=os.environ["LEIA_DELETION_LEDGER_REGION"],
                              endpoint_url=endpoint,
                              config=Config(connect_timeout=2, read_timeout=2, ignore_configured_endpoint_urls=True,
                                            retries={"total_max_attempts": 1}))
        ledger = Ledger(client, os.environ["LEIA_DELETION_LEDGER_TABLE"], os.environ["LEIA_DELETION_LEDGER_STREAM"],
                        bytes.fromhex(os.environ["LEIA_DELETION_LEDGER_KEY"]))
        if endpoint is None:
            description = client.describe_table(TableName=ledger.table)["Table"]
            expected = str(UUID(os.environ["LEIA_DELETION_LEDGER_TABLE_ID"]))
            if description.get("TableId") != expected or not description.get("DeletionProtectionEnabled"):
                raise LedgerError("Unexpected or unprotected deletion ledger table")
        return ledger
    except (BotoCoreError, ClientError, KeyError, ValueError):
        raise LedgerError("Deletion ledger configuration unavailable") from None
