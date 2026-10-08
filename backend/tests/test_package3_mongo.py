"""Opt-in local replica-set verification; never connect to production hosts."""
import os
import unittest
import uuid
from urllib.parse import urlsplit
from unittest.mock import patch

from motor.motor_asyncio import AsyncIOMotorClient
from tests.audit_support import server
from tests.test_package3_relationships import populate, controlled_race, RACE_KINDS
from tests.test_customer_deletion_mongo import FailingDatabase


class Package3MongoTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        uri = os.environ.get("XRAS_TEST_MONGO_URL")
        if not uri:
            self.skipTest("Local isolated Mongo replica set is not configured")
        parsed = urlsplit(uri)
        if (parsed.scheme != "mongodb" or parsed.hostname not in ("127.0.0.1", "localhost", "::1")
                or parsed.username or parsed.password or "," in parsed.netloc):
            self.skipTest("Package 3 requires an unauthenticated loopback-only test replica set")
        self.client = AsyncIOMotorClient(uri, serverSelectionTimeoutMS=3000)
        self.name = "xras_package3_test_" + uuid.uuid4().hex
        self.database = self.client[self.name]
        try:
            hello = await self.client.admin.command("hello")
        except Exception:
            self.client.close()
            self.skipTest("Local Mongo test runtime is unavailable")
        if not hello.get("setName") or hello.get("logicalSessionTimeoutMinutes") is None:
            self.client.close()
            self.skipTest("Local replica-set transaction support is required")
        async def cleanup():
            # Only this invocation's generated database is ever dropped.
            try:
                await self.client.drop_database(self.name)
            finally:
                self.client.close()
        self.addAsyncCleanup(cleanup)
        await populate(self.database)
        await self.database.devices.create_index("branch_id", unique=True,
            partialFilterExpression={"branch_id": {"$type": "string"}}, name="one_device_per_branch")
        patcher = patch.object(server, "db", self.database)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_real_track_delete_rollback(self):
        await self.database.files.insert_one({"id": "file", "customer_id": "own", "owner_type": "track",
                                             "owner_id": "track", "is_deleted": False})
        with patch.object(server, "db", FailingDatabase(self.database, "playlists", "update_many")):
            with self.assertRaises(RuntimeError):
                await server.delete_track("track", {"role": "manager", "customer_id": "own"})
        self.assertIsNotNone(await self.database.tracks.find_one({"id": "track"}))
        self.assertFalse((await self.database.files.find_one({"id": "file"}))["is_deleted"])
        self.assertEqual((await self.database.playlists.find_one({"id": "playlist"}))["track_ids"], ["track"])


for kind in RACE_KINDS:
    for reverse in (False, True):
        def make_test(race_kind, reverse_order):
            async def test(self):
                await controlled_race(self, self.database, race_kind, reverse_order, real=True)
            return test
        setattr(Package3MongoTests, "test_real_" + kind + ("_write_first" if reverse else "_delete_first"),
                make_test(kind, reverse))
