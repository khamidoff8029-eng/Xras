import asyncio
from datetime import datetime, timezone, timedelta
import unittest
from unittest.mock import patch
from fastapi import HTTPException
from tests.audit_support import Database, server
from music_controls import MusicCommand, MusicAck
import httpx


class MusicTests(unittest.IsolatedAsyncioTestCase):
    async def test_fresh_preparation_capability_allows_superseding_navigation_only(self):
        await self.db.devices.update_one({'id':'music'},{'$set':{'playback_progress':{'transition_protocol':1,'received_at':datetime.now(timezone.utc).isoformat()}}})
        first=await self.send('next');self.assertEqual(first['timeout_seconds'],900)
        await server.claim_music_command(await self.current())
        second=await self.send('pause');self.assertEqual(second['timeout_seconds'],60)
        await server.ack_music_command(first['id'],MusicAck(status='applied'),await self.current())
        current=await self.current();self.assertEqual(current['music_command']['id'],second['id']);self.assertEqual(current['music_command']['status'],'pending')
        with self.assertRaises(HTTPException):await self.send('next')

    async def test_stale_capability_cannot_bypass_command_serialization(self):
        await self.db.devices.update_one({'id':'music'},{'$set':{'playback_progress':{'transition_protocol':1,'received_at':'2000-01-01T00:00:00+00:00'}}})
        first=await self.send('next');self.assertEqual(first['timeout_seconds'],60)
        with self.assertRaises(HTTPException):await self.send('pause')

    async def make_database(self):
        return Database()

    async def asyncSetUp(self):
        self.db = await self.make_database()
        patcher = patch.object(server, "db", self.db)
        patcher.start()
        self.addCleanup(patcher.stop)
        await self.db.customers.insert_one({"id": "own", "active": True})
        self.device = {"id": "music", "customer_id": "own", "activated": True, "music_control_version": 1,
                       "api_key": "secret", "last_seen": datetime.now(timezone.utc).isoformat()}
        await self.db.devices.insert_one(self.device.copy())
        self.user = {"role": "manager", "customer_id": "own"}

    async def current(self):
        return await self.db.devices.find_one({"id": "music"})

    async def send(self, action="next", user=None, **kwargs):
        return await server.send_music_command("music", MusicCommand(action=action, **kwargs), user or self.user)

    async def test_tenant_roles_and_offline(self):
        for user in ({"role": "manager", "customer_id": "other"}, {"role": "viewer"}):
            with self.assertRaises(HTTPException): await self.send(user=user)
        await self.db.devices.update_one({"id": "music"}, {"$set": {"last_seen": "2000-01-01T00:00:00+00:00"}})
        with self.assertRaises(HTTPException): await self.send()

    async def test_concurrent_commands_claim_once_and_device_scoped_ack(self):
        results = await asyncio.gather(*(self.send() for _ in range(5)), return_exceptions=True)
        self.assertEqual(sum(isinstance(r, dict) for r in results), 1)
        current = await self.current()
        claims = await asyncio.gather(*(server.claim_music_command(current) for _ in range(5)))
        self.assertEqual(sum(bool(r["command"]) for r in claims), 1)
        cid = current["music_command"]["id"]
        await server.ack_music_command(cid, MusicAck(status="applied"), {"id": "other"})
        self.assertEqual((await self.current())["music_command"]["status"], "dispatched")
        await server.ack_music_command(cid, MusicAck(status="applied"), await self.current())
        self.assertEqual((await self.current())["music_command"]["status"], "applied")

    async def test_expiration_and_volume_ack_idempotency(self):
        command = await self.send("volume", user={"role": "xras"}, volume=27)
        await server.claim_music_command(await self.current())
        current = await self.current()
        for _ in range(2): await server.ack_music_command(command["id"], MusicAck(status="applied"), current)
        current = await self.current()
        self.assertEqual((current["volume"], current["volume_revision"]), (27, 1))
        await self.send()
        await self.db.devices.update_one({"id": "music"}, {"$set": {"music_command.expires_at": (datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()}})
        self.assertIsNone((await server.claim_music_command(await self.current()))["command"])
        await self.send()

    async def test_http_authentication_and_cross_customer_command(self):
        await self.db.users.insert_one({"id": "foreign", "email": "foreign@example.invalid", "role": "manager", "customer_id": "other", "active": True})
        await self.db.customers.insert_one({"id": "other", "active": True})
        with patch.dict("os.environ", {"JWT_SECRET": "music-tests-only-0123456789abcdef"}):
            token = server.create_access_token("foreign", "foreign@example.invalid")
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://isolated.invalid") as client:
                result = await client.post("/api/devices/music/music", json={"action": "next"})
                self.assertEqual(result.status_code, 401)
                result = await client.post("/api/devices/music/music", json={"action": "next"}, headers={"Authorization": "Bearer " + token})
                self.assertIn(result.status_code, (403, 404))
                result = await client.get("/api/player/music-command", headers={"X-Device-Key": "invalid"})
                self.assertEqual(result.status_code, 401)

    async def test_volume_ack_does_not_overwrite_a_newer_panel_revision(self):
        command = await self.send("volume", volume=27)
        await server.claim_music_command(await self.current())
        await self.db.devices.update_one({"id": "music"}, {"$set": {"volume": 80, "volume_revision": 1}})
        await server.ack_music_command(command["id"], MusicAck(status="applied"), await self.current())
        current = await self.current()
        self.assertEqual((current["volume"], current["volume_revision"]), (80, 1))
        self.assertEqual(current["music_command"]["status"], "failed")

    async def test_command_online_threshold_matches_device_status(self):
        await self.db.devices.update_one({"id": "music"}, {"$set": {
            "last_seen": (datetime.now(timezone.utc) - timedelta(seconds=100)).isoformat()}})
        with patch.object(server, "OFFLINE_AFTER", 120):
            command = await self.send()
        self.assertEqual(command["status"], "pending")

    async def test_http_xras_and_manager_permissions_and_all_player_commands(self):
        await self.db.customers.insert_one({"id": "other", "active": True})
        await self.db.devices.insert_one({**self.device, "id": "foreign-device", "customer_id": "other", "api_key": "foreign-key"})
        password = "Synthetic-Music-Test-Only!"
        for uid, role, cid in (("admin", "xras", None), ("own-manager", "manager", "own"), ("other-manager", "manager", "other")):
            await self.db.users.insert_one({"id": uid, "name": uid, "email": uid + "@example.invalid", "role": role,
                "customer_id": cid, "active": True, "password_hash": server.hash_password(password)})
        with patch.dict("os.environ", {"JWT_SECRET": "music-tests-only-0123456789abcdef"}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://isolated.invalid") as client:
                for uid, expected_ids, allowed in (
                    ("admin", {"music", "foreign-device"}, ("music", "foreign-device")),
                    ("own-manager", {"music"}, ("music",)),
                    ("other-manager", {"foreign-device"}, ("foreign-device",))):
                    login = await client.post("/api/auth/login", json={"email": uid + "@example.invalid", "password": password})
                    self.assertEqual(login.status_code, 200, login.text)
                    headers = {"Authorization": "Bearer " + login.json()["access_token"]}
                    listing = await client.get("/api/devices", headers=headers)
                    self.assertEqual(listing.status_code, 200)
                    self.assertEqual({row["id"] for row in listing.json()}, expected_ids)
                    self.assertNotIn("api_key", listing.text)
                    telemetry = await client.post("/api/operations/device-telemetry", headers=headers,
                        json={"device_ids": ["music", "foreign-device"]})
                    self.assertEqual({row["id"] for row in telemetry.json()}, expected_ids)
                    for did in ("music", "foreign-device"):
                        if did not in allowed:
                            forbidden = await client.post("/api/devices/" + did + "/music", headers=headers, json={"action": "next"})
                            self.assertIn(forbidden.status_code, (403, 404))
                            continue
                        key = "secret" if did == "music" else "foreign-key"
                        other_key = "foreign-key" if did == "music" else "secret"
                        for action in ("play", "pause", "next", "previous", "volume"):
                            payload = {"action": action, **({"volume": 37} if action == "volume" else {})}
                            sent = await client.post("/api/devices/" + did + "/music", headers=headers, json=payload)
                            self.assertEqual(sent.status_code, 200, sent.text)
                            command = sent.json()
                            claimed = await client.get("/api/player/music-command", headers={"X-Device-Key": key})
                            self.assertEqual(claimed.json()["command"]["id"], command["id"])
                            repeated = await client.get("/api/player/music-command", headers={"X-Device-Key": key})
                            self.assertIsNone(repeated.json()["command"])
                            path = "/api/player/music-command/" + command["id"] + "/ack"
                            await client.post(path, headers={"X-Device-Key": other_key}, json={"status": "applied"})
                            current = await self.db.devices.find_one({"id": did})
                            self.assertEqual(current["music_command"]["status"], "dispatched")
                            ack = await client.post(path, headers={"X-Device-Key": key}, json={"status": "applied"})
                            self.assertEqual(ack.status_code, 200)
                            current = await self.db.devices.find_one({"id": did})
                            self.assertEqual(current["music_command"]["status"], "applied")

    async def test_inactive_scopes_and_rotated_key_cannot_claim_commands(self):
        await self.send()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://isolated.invalid") as client:
            await self.db.devices.update_one({"id": "music"}, {"$set": {"api_key": "rotated"}})
            denied = await client.get("/api/player/music-command", headers={"X-Device-Key": "secret"})
            self.assertEqual(denied.status_code, 401)
            await self.db.customers.update_one({"id": "own"}, {"$set": {"active": False}})
            denied = await client.get("/api/player/music-command", headers={"X-Device-Key": "rotated"})
            self.assertEqual(denied.status_code, 403)
            self.assertEqual((await self.current())["music_command"]["status"], "pending")
