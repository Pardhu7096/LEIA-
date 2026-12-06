"""Create a disposable DynamoDB Local table in the release acceptance workflow."""

import os
import time

from botocore.exceptions import BotoCoreError
from deletion_ledger import configured_ledger

assert os.environ["LEIA_SYNTHETIC_CI"] == "1"
assert os.environ["LEIA_DELETION_TEST_ENDPOINT"] == "http://ledger:8000"
ledger = configured_ledger()
for attempt in range(30):
    try:
        ledger.client.create_table(
            TableName=ledger.table, KeySchema=[{"AttributeName": "stream", "KeyType": "HASH"},
                                               {"AttributeName": "idx", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "stream", "AttributeType": "S"},
                                  {"AttributeName": "idx", "AttributeType": "N"}],
            BillingMode="PAY_PER_REQUEST",
        )
        break
    except BotoCoreError:
        if attempt == 29:
            raise
        time.sleep(1)
ledger.initialize()
