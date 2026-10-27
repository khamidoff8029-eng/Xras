"""Server-clock policy and the same broadcast contracts on fake/real Mongo."""
import asyncio
from datetime import datetime, timedelta, timezone
import os
import unittest
import uuid
import socket
import sys
from pathlib import Path
from io import BytesIO
import wave
from urllib.parse import urlsplit
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from motor.motor_asyncio import AsyncIOMotorClient
import broadcast_engine as engine
from tests.audit_support import Database, server
from tests.test_package3_relationships import populate, MANAGER, XRAS

NOW = datetime(2026, 10, 8, 9, 0, 30, tzinfo=timezone.utc)


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


class SchedulePolicy(unittest.TestCase):
    def schedule(self, **extra):
        return {"id": "s", "type": "playlist", "active": True, "start_time": "12:00",
                "timezone": "Europe/Istanbul", **extra}

    def test_zone_date_weekday_intersection_and_explicit_end(self):
        self.assertIsNotNone(engine.schedule_window(self.schedule(date="2026-10-08", days=["Per"], end_time="13:00"), NOW))
        for extra in ({"date": "2026-10-09"}, {"days": ["Cum"]}, {"timezone": "UTC"}, {"active": False}):
            self.assertIsNone(engine.schedule_window(self.schedule(**extra), NOW))
        self.assertIsNone(engine.schedule_window(self.schedule(end_time="13:00"), NOW + timedelta(hours=1)))

    def test_no_end_playlist_restores_at_local_midnight(self):
        self.assertIsNotNone(engine.schedule_window(self.schedule(), NOW + timedelta(hours=8)))
        self.assertIsNone(engine.schedule_window(self.schedule(), datetime(2026, 10, 8, 21, tzinfo=timezone.utc)))

    def test_announcement_catchup_is_bounded(self):
        schedule = self.schedule(type="announcement")
        self.assertIsNotNone(engine.schedule_window(schedule, NOW + timedelta(minutes=4)))
        self.assertIsNone(engine.schedule_window(schedule, NOW + timedelta(minutes=5)))

    def test_dst_gap_skipped_fold_is_single_utc_occurrence(self):
        s = self.schedule(timezone="Europe/Berlin", start_time="02:30", type="announcement")
        self.assertIsNone(engine.schedule_window(s, datetime(2026, 3, 29, 1, 30, tzinfo=timezone.utc)))
        first = engine.schedule_window(s, datetime(2026, 10, 25, 0, 30, tzinfo=timezone.utc))
        self.assertIsNotNone(first)
        self.assertIsNone(engine.schedule_window(s, datetime(2026, 10, 25, 1, 30, tzinfo=timezone.utc)))

    def test_invalid_historical_data_fails_closed_and_model_rejects(self):
        for extra in ({"timezone": "invalid"}, {"start_time": "bad"}, {"end_time": "11:00"}):
            self.assertIsNone(engine.schedule_window(self.schedule(**extra), NOW))
        for extra in ({"timezone": "invalid"}, {"priority": 11}, {"priority": 0}):
            with self.assertRaises(ValueError):
                server.ScheduleIn(title="Test", type="playlist", ref_id="p", start_time="12:00", **extra)

    def test_playlist_conflict_priority_latest_start_and_stable_id(self):
        schedules = [self.schedule(id="z"), self.schedule(id="b", start_time="11:59"),
                     self.schedule(id="a"), self.schedule(id="high", priority=9, start_time="11:00")]
        ordered = sorted(schedules, key=lambda s: engine.playlist_rank(s, engine.schedule_window(s, NOW)))
        self.assertEqual([s["id"] for s in ordered], ["high", "a", "z", "b"])


class BroadcastContracts:
    async def prepare(self):
        await populate(self.db)
        await self.db.schedules.delete_many({})
        await self.db.branches.update_one({"id": "source"}, {"$set": {"active": True}})
        await self.db.devices.update_one({"id": "device"}, {"$set": {"api_key": "synthetic-key", "name": "Test", "current_playlist_id": "playlist"}})
        await self.db.announcements.update_one({"id": "announcement"}, {"$set": {
            "has_file": True, "storage_path": "synthetic/announcement.wav", "target_branch_ids": ["source"], "priority": 5}})
        self.device = await self.db.devices.find_one({"id": "device"}, {"_id": 0})
        self.addCleanup(patch.stopall)
        patch.object(server, "db", self.db).start()
        patch.object(server, "datetime", Clock).start()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://isolated.invalid")
        self.addAsyncCleanup(self.http.aclose)
        self.addCleanup(server.app.dependency_overrides.clear)

    async def broadcast(self, token="request-one"):
        return await server.broadcast_announcement("announcement", server.BroadcastIn(request_id=token), MANAGER)

    async def schedule(self, sid="schedule", **values):
        document = {"id": sid, "customer_id": "own", "type": "announcement", "ref_id": "announcement",
            "active": True, "start_time": "12:00", "timezone": "Europe/Istanbul", "priority": 5,
            "target_branch_ids": [], "target_device_ids": [], **values}
        await self.db.schedules.insert_one(document)

    async def test_manual_expiry_target_and_idempotent_panel_retry(self):
        first = await self.broadcast()
        self.assertEqual(await self.broadcast(), first)
        events = await server.due_announcements(self.device)
        self.assertEqual(len(events), 1)
        wrong = {**self.device, "id": "wrong", "branch_id": "active"}
        self.assertEqual(await server.due_announcements(wrong), [])
        self.assertEqual(await server.due_announcements(self.device, NOW + timedelta(minutes=5)), [])

    async def test_atomic_claim_concurrency_and_restart_dedup(self):
        await self.broadcast()
        event = (await server.due_announcements(self.device))[0]
        body = server.AnnouncementClaimIn(event_id=event["event_id"])
        claims = await asyncio.gather(*(server.claim_announcement("announcement", body, self.device) for _ in range(8)))
        self.assertEqual(sum(c["claimed"] for c in claims), 1)
        self.assertEqual(await self.db.broadcast_deliveries.count_documents({}), 1)
        fresh_device = await self.db.devices.find_one({"id": "device"}, {"_id": 0})
        self.assertEqual(await server.due_announcements(fresh_device), [])
        self.assertFalse((await server.claim_announcement("announcement", body, fresh_device))["claimed"])

    async def test_schedule_and_announcement_targets_intersect(self):
        await self.schedule(target_device_ids=["other-device"])
        self.assertEqual(await server.due_announcements(self.device), [])
        await self.db.schedules.update_one({"id": "schedule"}, {"$set": {"target_device_ids": ["device"]}})
        self.assertEqual(len(await server.due_announcements(self.device)), 1)
        await self.db.announcements.update_one({"id": "announcement"}, {"$set": {"target_branch_ids": ["active"]}})
        self.assertEqual(await server.due_announcements(self.device), [])

    async def test_duplicate_schedule_same_occurrence_and_priority_queue(self):
        await self.schedule("low", priority=2)
        await self.schedule("high", priority=9)
        events = await server.due_announcements(self.device)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["priority"], 9)
        await self.db.announcements.insert_one({"id": "second", "customer_id": "own", "active": True,
            "has_file": True, "storage_path": "synthetic/second.wav", "priority": 10,
            "broadcast_id": "second", "broadcast_at": NOW.isoformat()})
        self.assertEqual([e["id"] for e in await server.due_announcements(self.device)], ["second", "announcement"])
        await self.db.announcements.update_one({"id": "second"}, {"$set": {"priority": 8}})
        self.assertEqual([e["id"] for e in await server.due_announcements(self.device)], ["announcement", "second"])

    async def test_claim_rechecks_key_activation_customer_branch_and_expiry(self):
        await self.broadcast()
        event = (await server.due_announcements(self.device))[0]
        body = server.AnnouncementClaimIn(event_id=event["event_id"])
        for collection, query, field in (("devices", {"id": "device"}, "activated"),
            ("customers", {"id": "own"}, "active"), ("branches", {"id": "source"}, "active")):
            await self.db[collection].update_one(query, {"$set": {field: False}})
            with self.assertRaises(HTTPException) as caught:
                await server.claim_announcement("announcement", body, self.device)
            self.assertEqual(caught.exception.status_code, 403)
            await self.db[collection].update_one(query, {"$set": {field: True}})
        await self.db.devices.update_one({"id": "device"}, {"$set": {"api_key": "rotated"}})
        with self.assertRaises(HTTPException):
            await server.claim_announcement("announcement", body, self.device)
        self.assertEqual(await self.db.broadcast_deliveries.count_documents({}), 0)

    async def test_foreign_role_scope_and_http_player_contract(self):
        await self.broadcast()
        with self.assertRaises(HTTPException):
            await server.broadcast_announcement("announcement", server.BroadcastIn(request_id="denied"), {"role": "manager", "customer_id": "other"})
        response = await self.http.get("/api/player/announcements", headers={"X-Device-Key": "synthetic-key"})
        self.assertEqual(response.status_code, 200)
        event = response.json()["events"][0]
        response = await self.http.post("/api/player/announcements/announcement/claim", headers={"X-Device-Key": "synthetic-key"}, json={"event_id": event["event_id"]})
        self.assertEqual(response.json(), {"claimed": True})
        response = await self.http.post("/api/player/announcements/announcement/claim", headers={"X-Device-Key": "invalid"}, json={"event_id": event["event_id"]})
        self.assertEqual(response.status_code, 401)

    async def test_playlist_override_conflict_fallback_without_mutating_assignment(self):
        await self.db.playlists.insert_one({"id": "scheduled", "customer_id": "own", "active": True, "track_ids": ["track"]})
        await self.schedule(type="playlist", ref_id="scheduled", end_time="13:00", priority=9)
        playlist, sid = await server.effective_playlist(self.device)
        self.assertEqual((playlist["id"], sid), ("scheduled", "schedule"))
        self.assertEqual((await server.player_config(self.device))["current_playlist_id"], "scheduled")
        self.assertEqual((await server.player_playlist(self.device))["tracks"][0]["id"], "track")
        self.assertEqual((await self.db.devices.find_one({"id": "device"}))["current_playlist_id"], "playlist")
        playlist, sid = await server.effective_playlist(self.device, NOW + timedelta(hours=1))
        self.assertEqual((playlist["id"], sid), ("playlist", None))
        await self.db.playlists.update_one({"id": "scheduled"}, {"$set": {"active": False}})
        self.assertEqual((await server.effective_playlist(self.device))[0]["id"], "playlist")

    async def test_claim_rollback_and_delivery_cleanup(self):
        from tests.test_customer_deletion_mongo import FailingDatabase
        await self.broadcast()
        event = (await server.due_announcements(self.device))[0]
        before = await self.db.customers.find_one({"id": "own"})
        with patch.object(server, "db", FailingDatabase(self.db, "broadcast_deliveries", "insert_one")):
            with self.assertRaises(RuntimeError):
                await server.claim_announcement("announcement", server.AnnouncementClaimIn(event_id=event["event_id"]), self.device)
        self.assertEqual(await self.db.customers.find_one({"id": "own"}), before)
        await server.claim_announcement("announcement", server.AnnouncementClaimIn(event_id=event["event_id"]), self.device)
        await server.delete_announcement("announcement", MANAGER)
        self.assertEqual(await self.db.broadcast_deliveries.count_documents({}), 0)

    async def test_loopback_player_download_claim_duck_restore_and_dedup(self):
        """Actual urllib Player + HTTP API + real/fake DB; audio engine is synthetic."""
        import uvicorn
        player_folder = str(Path(__file__).resolve().parents[2] / "windows-player")
        sys.path.insert(0, player_folder)
        try:
            from player import Client as PlayerClient
            from playback import PlaybackStop
            import preparation  # Load lazy Player dependency before restoring sys.path.
            from announcements import run_announcements
        finally:
            sys.path.remove(player_folder)
        from unittest.mock import Mock
        buffer = BytesIO()
        with wave.open(buffer, "wb") as audio:
            audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000)
            audio.writeframes(b"\0\0" * 800)
        payload = buffer.getvalue()
        await self.db.announcements.update_one({"id": "announcement"}, {"$set": {"content_type": "audio/wav"}})
        await self.db.files.insert_one({"id": "audio", "owner_type": "announcement", "owner_id": "announcement",
            "customer_id": "own", "storage_path": "synthetic/announcement.wav", "is_deleted": False})
        await self.schedule()
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.setblocking(False)
        port = listener.getsockname()[1]
        host = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=port,
            lifespan="off", log_level="critical", access_log=False))
        task = asyncio.create_task(host.serve(sockets=[listener]))
        stop, music, voice = PlaybackStop(), Mock(), Mock()
        stop.bind(music); stop.backend_volume = 60; stop.active_audio = True
        voice.playing.return_value = False
        waits = []
        def wait(seconds):
            waits.append(seconds)
            if len(waits) == 2: stop.set()
            return stop.is_set()
        stop.wait = wait
        try:
            async def ready():
                while not host.started:
                    if task.done(): await task
                    await asyncio.sleep(0.01)
            await asyncio.wait_for(ready(), 5)
            client = PlayerClient("http://127.0.0.1:%d" % port, "synthetic-key")
            with patch.object(server, "get_object", side_effect=lambda path: (BytesIO(payload), "audio/wav")):
                await asyncio.wait_for(asyncio.to_thread(run_announcements, client, stop, Mock(), lambda: voice), 15)
            voice.start.assert_called_once()
            self.assertEqual([c.args[0] for c in music.set_volume.call_args_list], [12, 60])
            self.assertFalse(voice.start.call_args.args[0].exists())
            self.assertEqual(await self.db.broadcast_deliveries.count_documents({}), 1)
            self.assertEqual(await server.due_announcements(self.device), [])
        finally:
            stop.set()
            host.should_exit = True
            await asyncio.wait_for(task, 5)
            listener.close()


class FakeBroadcastContracts(BroadcastContracts, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Database()
        await self.prepare()


class RealBroadcastContracts(BroadcastContracts, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        uri = os.environ.get("XRAS_TEST_MONGO_URL", "")
        parsed = urlsplit(uri)
        if (parsed.scheme != "mongodb" or parsed.hostname not in ("localhost", "127.0.0.1", "::1")
                or parsed.username or parsed.password or "," in parsed.netloc):
            self.skipTest("Explicit isolated loopback replica set is not configured")
        self.mongo = AsyncIOMotorClient(uri, serverSelectionTimeoutMS=3000)
        self.addCleanup(self.mongo.close)
        hello = await self.mongo.admin.command("hello")
        if not hello.get("setName") or not hello.get("isWritablePrimary"):
            self.skipTest("Writable test replica-set primary is required")
        self.name = "xras_package6_test_" + uuid.uuid4().hex
        self.db = self.mongo[self.name]
        self.addAsyncCleanup(self.mongo.drop_database, self.name)
        await self.prepare()
