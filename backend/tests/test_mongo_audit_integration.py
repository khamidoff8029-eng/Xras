"""Opt-in MongoDB verification, isolated in a fresh random test database."""
import asyncio
import os
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from motor.motor_asyncio import AsyncIOMotorClient
from tests.audit_support import server


@unittest.skipUnless(os.environ.get("XRAS_TEST_MONGO_URL"), "Real MongoDB verification requires XRAS_TEST_MONGO_URL")
class MongoAuditIntegrationTests(unittest.TestCase):
    def test_device_create_persist_list_and_player_key_lifecycle(self):
        class Api:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def get(self, path, **kwargs):
                return await self.request("GET", path, **kwargs)

            async def post(self, path, **kwargs):
                return await self.request("POST", path, **kwargs)

            async def request(self, method, path, headers=None, json=None):
                import json as codec
                messages = []
                async def receive():
                    return {"type": "http.request", "body": codec.dumps(json or {}).encode(), "more_body": False}
                async def send(message):
                    messages.append(message)
                await server.app({
                    "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                    "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
                    "query_string": b"", "root_path": "",
                    "headers": [(b"content-type", b"application/json")] + [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
                    "client": ("127.0.0.1", 1234), "server": ("test", 80),
                }, receive, send)
                status = next(m["status"] for m in messages if m["type"] == "http.response.start")
                body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
                return SimpleNamespace(status_code=status, json=lambda: codec.loads(body))

        async def run():
            client = AsyncIOMotorClient(os.environ["XRAS_TEST_MONGO_URL"], serverSelectionTimeoutMS=5000)
            name = "xras_device_regression_" + uuid.uuid4().hex
            db = client[name]
            admin = {"role": "xras"}
            manager = {"role": "manager", "customer_id": "own"}
            try:
                await db.customers.insert_many([{"id": "own", "active": True}, {"id": "other", "active": True}])
                await db.branches.insert_many([
                    {"id": "branch", "customer_id": "own", "active": True},
                    {"id": "foreign", "customer_id": "other", "active": True},
                ])
                with patch.object(server, "db", db):
                    async def current_user():
                        return admin
                    server.app.dependency_overrides[server.get_current_user] = current_user
                    async with Api() as api:
                        response = await api.post("/api/devices", json={"name": "New Player", "customer_id": "own", "branch_id": "branch", "activated": True})
                        self.assertEqual(response.status_code, 201)
                        device = response.json()
                        # Read through a second client to verify database persistence.
                        reader = AsyncIOMotorClient(os.environ["XRAS_TEST_MONGO_URL"])
                        try:
                            saved = await reader[name].devices.find_one({"id": device["id"]})
                            self.assertTrue(saved is not None and saved["api_key"] == device["api_key"])
                        finally:
                            reader.close()
                        listing = (await api.get("/api/devices")).json()
                        self.assertEqual([d["id"] for d in listing], [device["id"]])
                        self.assertTrue(all("api_key" not in d for d in listing))
                        headers = {"X-Device-Key": device["api_key"]}
                        for route in ("config", "playlist"):
                            self.assertEqual((await api.get("/api/player/" + route, headers=headers)).status_code, 200)
                        self.assertEqual((await api.post("/api/player/heartbeat", headers=headers, json={})).status_code, 200)
                        self.assertEqual((await api.get("/api/player/config", headers={"X-Device-Key": "invalid-test-value"})).status_code, 401)
                        rotated = (await api.post("/api/devices/" + device["id"] + "/rotate-key")).json()
                        self.assertEqual((await api.get("/api/player/config", headers=headers)).status_code, 401)
                        self.assertEqual((await api.get("/api/player/config", headers={"X-Device-Key": rotated["api_key"]})).status_code, 200)
                        server.app.dependency_overrides[server.get_current_user] = lambda: manager
                        denied = await api.post("/api/devices", json={"name": "Denied", "customer_id": "other", "branch_id": "foreign"})
                        self.assertEqual(denied.status_code, 400)
                        server.app.dependency_overrides[server.get_current_user] = lambda: {"role": "manager", "customer_id": "other"}
                        self.assertEqual((await api.get("/api/devices")).json(), [])
            finally:
                server.app.dependency_overrides.clear()
                await client.drop_database(name)
                client.close()
        asyncio.run(run())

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
