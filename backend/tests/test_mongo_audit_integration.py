"""Opt-in MongoDB verification, isolated in a fresh random test database."""
import asyncio
import os
import unittest
import uuid
from unittest.mock import patch

from fastapi import HTTPException
from motor.motor_asyncio import AsyncIOMotorClient
from tests.audit_support import server


@unittest.skipUnless(os.environ.get("XRAS_TEST_MONGO_URL"), "Real MongoDB verification requires XRAS_TEST_MONGO_URL")
class MongoAuditIntegrationTests(unittest.TestCase):
    def test_database_enforced_branch_uniqueness_and_login_counter(self):
        async def run():
            client = AsyncIOMotorClient(os.environ["XRAS_TEST_MONGO_URL"], serverSelectionTimeoutMS=5000)
            name = "xras_audit_" + uuid.uuid4().hex
            db = client[name]
            try:
                await client.admin.command("ping")
                with patch.object(server, "db", db), patch.dict(os.environ, {
                    "ADMIN_EMAIL": "audit@example.com", "ADMIN_PASSWORD": "local-audit-only",
                }):
                    await server.seed()
                    await db.customers.insert_one({"id": "own"})
                    await db.branches.insert_one({"id": "branch", "customer_id": "own"})
                    manager = {"role": "manager", "customer_id": "own"}
                    results = await asyncio.gather(*(server.create_device(
                        server.DeviceIn(name="Player", branch_id="branch"), manager) for _ in range(8)),
                        return_exceptions=True)
                    self.assertEqual(sum(isinstance(r, dict) for r in results), 1)
                    self.assertEqual(sum(isinstance(r, HTTPException) and r.status_code == 409 for r in results), 7)
                    self.assertEqual(await db.devices.count_documents({"branch_id": "branch"}), 1)
                    for _ in range(2):
                        await server.create_device(server.DeviceIn(name="Unassigned"), manager)
                    await asyncio.gather(*(server.login(server.LoginIn(email="missing@example.com", password="wrong"), None)
                                           for _ in range(8)), return_exceptions=True)
                    self.assertEqual(await db.login_attempts.count_documents({"identifier": "missing@example.com"}), 1)
                    self.assertGreaterEqual((await db.login_attempts.find_one({"identifier": "missing@example.com"}))["count"], 5)
            finally:
                # Only this test's freshly generated database is cleaned up.
                await client.drop_database(name)
                client.close()
        asyncio.run(run())
