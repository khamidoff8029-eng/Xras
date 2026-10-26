"""Package 13 contracts on a fresh real loopback replica-set database."""
import asyncio
import os
import unittest
from urllib.parse import urlsplit
import uuid

from motor.motor_asyncio import AsyncIOMotorClient
from tests import test_package13_operations as contracts
from tests.test_package6_broadcast import BroadcastContracts
from tests.test_package7_controls import STAFF
from tests.audit_support import server


class RealOperationsTests(unittest.IsolatedAsyncioTestCase):
    event = contracts.OperationsTests.event
    prepare = contracts.OperationsTests.prepare
    state = contracts.OperationsTests.state

    async def asyncSetUp(self):
        uri = os.environ.get('XRAS_TEST_MONGO_URL', '')
        parsed = urlsplit(uri)
        if (parsed.scheme != 'mongodb' or parsed.hostname != '127.0.0.1'
                or parsed.username or parsed.password or ',' in parsed.netloc):
            self.skipTest('Owned loopback replica set required')
        client = AsyncIOMotorClient(uri, tz_aware=True, serverSelectionTimeoutMS=3000)
        self.addCleanup(client.close)
        hello = await client.admin.command('hello')
        self.assertTrue(hello.get('setName') and hello.get('isWritablePrimary'))
        name = 'xras_package13_test_' + uuid.uuid4().hex
        self.db = client[name]
        self.addAsyncCleanup(client.drop_database, name)
        await BroadcastContracts.prepare(self)
        await self.db.users.insert_one(STAFF.copy())

    async def test_concurrent_publication_has_one_persistent_identity(self):
        body = server.BroadcastIn(request_id='synthetic-concurrent-request')
        results = await asyncio.gather(*(server.broadcast_announcement('announcement', body, STAFF) for _ in range(8)))
        self.assertTrue(all(result == results[0] for result in results))
        self.assertEqual(await self.db.publication_targets.count_documents({}), 1)


# Reuse the same behavioral assertions as the in-memory contracts, with real
# transactions, BSON dates, aggregation and persistence rather than fake DB calls.
for name in (
    'test_snapshot_external_ack_is_available_and_tenant_scoped',
    'test_duplicate_prepare_does_not_extend_hold_or_consume_attempt',
    'test_concurrent_different_prepares_only_one_owner',
    'test_only_three_pre_start_retries_with_backoff_and_terminal_failure',
    'test_lost_commit_response_retry_never_writes_a_second_publication',
    'test_audit_success_tenant_read_and_secret_redaction',
):
    setattr(RealOperationsTests, name, getattr(contracts.OperationsTests, name))
