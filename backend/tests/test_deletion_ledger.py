from copy import deepcopy
from pathlib import Path
import sys
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deletion_ledger import GENESIS, Ledger, LedgerError


class MemoryDynamo:
    """Minimal atomic ledger transport with controlled synthetic failure points."""

    def __init__(self):
        self.items = {}
        self.failure = None

    @staticmethod
    def key(value):
        return value["stream"]["S"], int(value["idx"]["N"])

    def get_item(self, *, Key, ConsistentRead, **_):
        assert ConsistentRead
        item = self.items.get(self.key(Key))
        return {"Item": deepcopy(item)} if item is not None else {}

    def put_item(self, *, Item, **_):
        key = self.key(Item)
        if key in self.items:
            raise self.error()
        self.items[key] = deepcopy(Item)

    @staticmethod
    def error():
        return ClientError({"Error": {"Code": "TransactionCanceledException"}}, "SyntheticWrite")

    def transact_write_items(self, *, TransactItems):
        event = TransactItems[0]["Put"]["Item"]
        update = TransactItems[1]["Update"]
        head = self.items[self.key(update["Key"])]
        values = update["ExpressionAttributeValues"]
        if (self.failure == "before" or self.key(event) in self.items
                or (head["sequence"], head["digest"], head["signature"])
                != (values[":old"], values[":previous"], values[":old_sig"])):
            raise self.error()
        self.items[self.key(event)] = deepcopy(event)
        head.update(sequence=values[":new"], digest=values[":digest"], signature=values[":signature"])
        if self.failure == "after":
            raise self.error()


@pytest.fixture
def journal():
    transport = MemoryDynamo()
    ledger = Ledger(transport, "synthetic", str(uuid4()), b"x" * 32)
    ledger.initialize()
    return ledger, transport


def test_missing_head_and_authoritatively_empty_journal(journal):
    ledger, transport = journal
    assert ledger.pending(GENESIS) == ([], GENESIS)
    with pytest.raises(LedgerError):
        ledger.initialize()
    transport.items.clear()
    with pytest.raises(LedgerError, match="unavailable"):
        ledger.pending(GENESIS)


@pytest.mark.parametrize("damage", ["missing", "corrupted", "duplicate", "stale", "empty"])
def test_reject_untrustworthy_journal(journal, damage):
    ledger, transport = journal
    account = uuid4()
    first = ledger.record(GENESIS, account, "a" * 64)
    head = transport.key(ledger.item_key("head", 0))
    first_head = deepcopy(transport.items[head])
    second = ledger.record(first.checkpoint, uuid4(), "b" * 64 if damage != "duplicate" else "a" * 64)
    key = transport.key(ledger.item_key("event", 2))
    local = GENESIS
    if damage == "missing":
        del transport.items[key]
    elif damage == "corrupted":
        transport.items[key]["account"]["S"] = str(uuid4())
    elif damage == "stale":
        transport.items[head] = first_head
        local = second.checkpoint
    elif damage == "empty":
        transport.items = {head: transport.items[head]}
    with pytest.raises(LedgerError):
        ledger.pending(local)


def test_remote_commit_survives_lost_response(journal):
    ledger, transport = journal
    account = uuid4()
    receipt = "a" * 64
    transport.failure = "before"
    with pytest.raises(LedgerError):
        ledger.record(GENESIS, account, receipt)
    assert ledger.head() == GENESIS
    transport.failure = "after"
    with pytest.raises(LedgerError):
        ledger.record(GENESIS, account, receipt)
    events, target = ledger.pending(GENESIS)
    assert len(events) == 1 and events[0].checkpoint == target
    assert ledger.record(GENESIS, account, receipt) == events[0]
    with pytest.raises(LedgerError, match="reconciled"):
        ledger.record(GENESIS, uuid4(), "b" * 64)
