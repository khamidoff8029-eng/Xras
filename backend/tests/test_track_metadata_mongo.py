"""Metadata contracts on a fresh runner-owned loopback replica set."""
import os
from urllib.parse import urlsplit
from uuid import uuid4
from motor.motor_asyncio import AsyncIOMotorClient
from tests import test_track_metadata as contracts


class RealMetadataTests(contracts.MetadataTests):
    async def make_database(self):
        uri = os.environ.get("XRAS_TEST_MONGO_URL", "")
        parsed = urlsplit(uri)
        if (parsed.scheme != "mongodb" or parsed.hostname != "127.0.0.1"
                or parsed.username or parsed.password or "," in parsed.netloc):
            self.skipTest("Owned loopback replica set required")
        client = AsyncIOMotorClient(uri, serverSelectionTimeoutMS=3000)
        self.addCleanup(client.close)
        hello = await client.admin.command("hello")
        self.assertTrue(hello.get("setName") and hello.get("isWritablePrimary"))
        name = "xras_metadata_test_" + uuid4().hex
        self.addAsyncCleanup(client.drop_database, name)
        return client[name]
