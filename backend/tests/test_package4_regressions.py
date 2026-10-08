"""Package 4 policies and contracts: isolated fake DB, never production credentials."""
from datetime import datetime, timedelta, timezone
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException
from tests.audit_support import Database, server
from tests.test_package2_regressions import VALID
from tests.test_package3_relationships import MANAGER, XRAS, populate


class Contracts(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Database()
        await populate(self.db)
        await self.db.devices.update_one({"id": "device"}, {"$set": {"api_key": "synthetic-old-key", "name": "Device"}})
        self.patcher = patch.object(server, "db", self.db); self.patcher.start()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://isolated.invalid")

    async def asyncTearDown(self):
        await self.client.aclose(); self.patcher.stop()
        server.app.dependency_overrides.clear()

    async def test_manager_delete_recreate_and_assignment_policy(self):
        for call in (
            lambda: server.delete_device("device", MANAGER),
            lambda: server.create_device(server.DeviceIn(name="New", activated=True), MANAGER),
            lambda: server.create_device(server.DeviceIn(name="New", branch_id="inactive", activated=True), MANAGER),
            lambda: server.update_device("device", server.DeviceUpdateIn(branch_id="active"), MANAGER),
            lambda: server.update_device("device", server.DeviceUpdateIn(branch_id=None), MANAGER),
        ):
            with self.assertRaises(HTTPException) as caught: await call()
            self.assertEqual(caught.exception.status_code, 403)
        self.assertIsNotNone(await self.db.devices.find_one({"id": "device"}))
        draft = await server.create_device(server.DeviceIn(name="Draft", activated=False), MANAGER)
        with self.assertRaises(HTTPException):
            await server.update_device(draft["id"], server.DeviceUpdateIn(activated=True), MANAGER)
        await server.update_device(draft["id"], server.DeviceUpdateIn(branch_id="active", activated=True), MANAGER)
        with self.assertRaises(HTTPException):
            await server.update_device(draft["id"], server.DeviceUpdateIn(branch_id="inactive"), MANAGER)
        with self.assertRaises(HTTPException):
            await server.update_device(draft["id"], server.DeviceUpdateIn(branch_id=None), MANAGER)
        await server.update_device(draft["id"], server.DeviceUpdateIn(branch_id=None, activated=False), MANAGER)

    async def test_xras_deleted_key_and_recreated_key_scope(self):
        for endpoint in ("config", "playlist", "announcements"):
            self.assertEqual((await self.client.get("/api/player/" + endpoint, headers={"X-Device-Key": "synthetic-old-key"})).status_code, 403)
        self.assertEqual((await self.client.get("/api/audio/track/track", headers={"X-Device-Key": "synthetic-old-key"})).status_code, 403)
        await server.delete_device("device", XRAS)
        self.assertEqual((await self.client.get("/api/player/config", headers={"X-Device-Key": "synthetic-old-key"})).status_code, 401)
        created = await server.create_device(server.DeviceIn(name="Central", customer_id="own", activated=True), XRAS)
        key = {"X-Device-Key": created["api_key"]}
        for endpoint in ("config", "playlist"):
            self.assertEqual((await self.client.get("/api/player/" + endpoint, headers=key)).status_code, 200)
        await self.db.customers.update_one({"id": "own"}, {"$set": {"active": False}})
        self.assertEqual((await self.client.get("/api/player/config", headers=key)).status_code, 403)

    async def test_inactive_customer_and_foreign_tenant(self):
        with self.assertRaises(HTTPException):
            await server.create_device(server.DeviceIn(name="Foreign", customer_id="other", branch_id="foreign", activated=True), MANAGER)
        with self.assertRaises(HTTPException):
            await server.create_device(server.DeviceIn(name="Foreign", branch_id="foreign", activated=True), MANAGER)
        await self.db.customers.update_one({"id": "own"}, {"$set": {"active": False}})
        with self.assertRaises(HTTPException) as caught:
            await server.create_device(server.DeviceIn(name="Inactive", branch_id="active", activated=True), MANAGER)
        self.assertEqual(caught.exception.status_code, 403)

    async def test_active_branch_create_and_delete(self):
        device = await server.create_device(server.DeviceIn(name="Active", branch_id="active", activated=True), MANAGER)
        self.assertEqual((await self.client.get("/api/player/playlist", headers={"X-Device-Key": device["api_key"]})).status_code, 200)
        await server.delete_device(device["id"], MANAGER)
        self.assertEqual((await self.client.get("/api/player/config", headers={"X-Device-Key": device["api_key"]})).status_code, 401)

    async def test_invalid_heartbeat_never_mutates_device(self):
        await self.db.branches.update_one({"id": "source"}, {"$set": {"active": True}})
        headers = {"X-Device-Key": "synthetic-old-key", "Content-Type": "application/json"}
        before = await self.db.devices.find_one({"id": "device"})
        invalid = [{"ip": {}}, {"version": []}, {"ip": "x" * 65}, {"version": "x" * 65},
            {"unknown": 1}, {"reported_volume": True}, {"reported_volume": 101}, {"reported_volume": "50"},
            {"playback_state": "arbitrary"}, {"current_track_id": "../private"}, {"last_playback_error": "secret/path"}, [], None]
        for value in invalid:
            with self.subTest(value=value):
                response = await self.client.post("/api/player/heartbeat", content=json.dumps(value), headers=headers)
                self.assertEqual(response.status_code, 422)
                self.assertEqual(await self.db.devices.find_one({"id": "device"}), before)
        for content, status in ((b"{", 422), (b"\xff", 422), (b"x" * 4097, 413), (b"", 422), (b"[" * 1500 + b"]" * 1500, 422)):
            self.assertEqual((await self.client.post("/api/player/heartbeat", content=content, headers=headers)).status_code, status)
            self.assertEqual(await self.db.devices.find_one({"id": "device"}), before)
        response = await self.client.post("/api/player/heartbeat", content=b"bad", headers={**headers, "Content-Type": "text/plain"})
        self.assertEqual(response.status_code, 415)
        self.assertEqual(await self.db.devices.find_one({"id": "device"}), before)

    async def test_legacy_and_telemetry_heartbeat(self):
        await self.db.branches.update_one({"id": "source"}, {"$set": {"active": True}})
        headers = {"X-Device-Key": "synthetic-old-key"}
        for body in ({}, {"ip": "127.0.0.1", "version": "0.1.0"},
                     {"playback_state": "retrying", "current_track_id": None, "reported_volume": 40, "last_playback_error": "download"}):
            self.assertEqual((await self.client.post("/api/player/heartbeat", json=body, headers=headers)).status_code, 200)
        device = await self.db.devices.find_one({"id": "device"})
        self.assertEqual(device["ip"], "127.0.0.1")
        self.assertEqual(device["playback_state"], "retrying")
        self.assertEqual(server.effective_status(device), "online")
        await self.client.post("/api/player/heartbeat", json={}, headers=headers)
        self.assertIsNone((await self.db.devices.find_one({"id": "device"}))["playback_state"])

    async def test_common_status_across_lists_and_dashboard(self):
        await self.db.branches.update_one({"id": "source"}, {"$set": {"active": True}})
        fresh = datetime.now(timezone.utc).isoformat()
        stale = (datetime.now(timezone.utc) - timedelta(seconds=server.OFFLINE_AFTER + 10)).isoformat()
        for status, seen, activated, branch_active, customer_active, expected in (
            ("online", fresh, True, True, True, "online"), ("online", stale, True, True, True, "offline"),
            ("online", None, True, True, True, "offline"), ("offline", fresh, True, True, True, "offline"),
            ("online", fresh, False, True, True, "offline"), ("online", fresh, True, False, True, "offline"),
            ("online", fresh, True, True, False, "offline")):
            await self.db.devices.update_one({"id": "device"}, {"$set": {"status": status, "last_seen": seen, "activated": activated}})
            await self.db.branches.update_one({"id": "source"}, {"$set": {"active": branch_active}})
            await self.db.customers.update_one({"id": "own"}, {"$set": {"active": customer_active}})
            device = (await server.list_devices(user=MANAGER))[0]
            branch = next(b for b in await server.list_branches(user=MANAGER) if b["id"] == "source")
            self.assertEqual(device["status"], expected)
            self.assertEqual(branch["device"]["status"], expected)
            stats = await server.dashboard_summary(user=MANAGER)
            self.assertEqual(stats["online_devices"], int(expected == "online"))


class SeedAndReadiness(unittest.IsolatedAsyncioTestCase):
    async def test_transaction_topology_and_wire_version(self):
        db = Database()
        for hello, expected in (({}, False), ({"setName": "test", "logicalSessionTimeoutMinutes": 30, "maxWireVersion": 6}, False),
            ({"setName": "test", "logicalSessionTimeoutMinutes": 30, "maxWireVersion": 7}, True),
            ({"msg": "isdbgrid", "logicalSessionTimeoutMinutes": 30, "maxWireVersion": 7}, False),
            ({"msg": "isdbgrid", "logicalSessionTimeoutMinutes": 30, "maxWireVersion": 8}, True)):
            with patch.object(server, "db", db), patch.object(db.client, "command", AsyncMock(return_value=hello)):
                self.assertEqual(await server.customer_transactions_supported(), expected)

    async def test_seed_password_boundaries_and_restart(self):
        for password, valid in (("x", False), ("1234567", False), (" " * 8, False), ("a" * 72, True),
                                ("a" * 73, False), ("ş" * 36, True), ("ş" * 37, False), (" a123456", True)):
            db = Database()
            with self.subTest(length=len(password), valid=valid), patch.object(server, "db", db), \
                 patch.dict(server.os.environ, {"ADMIN_EMAIL": "seed@example.invalid", "ADMIN_PASSWORD": password}), \
                 patch.object(server, "hash_password", return_value="synthetic-hash") as hashing:
                if valid:
                    await server.seed(); hashing.assert_called_once_with(password)
                    hashing.reset_mock()
                    with patch.dict(server.os.environ, {"ADMIN_PASSWORD": "x"}): await server.seed()
                    hashing.assert_not_called()
                    self.assertEqual(await db.users.count_documents({}), 1)
                else:
                    with self.assertRaises(RuntimeError) as caught: await server.seed()
                    self.assertNotIn(password, str(caught.exception)) if len(password) > 1 else None
                    hashing.assert_not_called()
                    self.assertEqual(await db.users.count_documents({}), 0)

    async def test_production_capability_and_development_standalone(self):
        for production, capability in ((True, True), (True, False), (False, False)):
            db = Database(transactions=capability)
            env = {**VALID, "XRAS_ENV": "production" if production else "development"}
            with patch.object(server, "db", db), patch.object(server, "client", db.client), \
                 patch.dict(server.os.environ, env, clear=True), patch.object(server, "_readiness_checked", 0), \
                 patch.object(server, "init_storage", return_value="synthetic"), patch.object(server, "storage_key", "synthetic"):
                response = await server.readiness()
                self.assertEqual(response.status_code, 200 if not production or capability else 503)
                checks = json.loads(response.body)["checks"]
                self.assertEqual(checks.get("transactions"), capability if production else None)
