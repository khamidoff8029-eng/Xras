"""Emergency accounting, tenant boundaries and ACK protocols on fake/real Mongo."""
import asyncio
from datetime import datetime, timezone, timedelta
import os
import unittest
import uuid
from urllib.parse import urlsplit
from unittest.mock import patch
from fastapi import HTTPException
from motor.motor_asyncio import AsyncIOMotorClient

from tests.audit_support import Database, server
from tests import test_package6_broadcast as previous
from player_controls import EmergencyPolicy, EmergencyReserve, EmergencyTransition, DeliveryPrepare, DeliveryTransition, month_key

STAFF = {"id": "staff", "role": "manager", "customer_id": "own", "email": "staff@example.invalid", "active": True}


class ControlsContracts:
    async def prepare(self):
        await previous.BroadcastContracts.prepare(self)
        await self.db.users.insert_one(STAFF.copy())
        await self.db.devices.insert_one({"id": "second", "customer_id": "own", "branch_id": "active",
            "activated": True, "api_key": "second-key", "name": "Second"})

    async def reserve(self, rid=None, user=STAFF, device=None):
        return await server.reserve_emergency(EmergencyReserve(request_id=rid or uuid.uuid4().hex,
            text_hash="a" * 64, locale="tr-TR"), device or self.device, user)

    async def state(self, rid, phase, device=None):
        return await server.emergency_transition(rid, EmergencyTransition(phase=phase), device or self.device)

    async def normal(self):
        await server.broadcast_announcement("announcement", server.BroadcastIn(request_id="normal"), STAFF)
        return (await server.due_announcements(self.device))[0]

    async def test_defaults_calendar_month_timezone_and_validation(self):
        q = await server.emergency_status(self.device)
        self.assertEqual((q["limit"], q["used"], q["remaining"], q["timezone"], q["month"]), (50, 0, 50, "Europe/Istanbul", "2026-10"))
        self.assertEqual(month_key(self.device, datetime(2026, 9, 30, 20, 59, tzinfo=timezone.utc)), "2026-09")
        self.assertEqual(month_key(self.device, datetime(2026, 9, 30, 21, tzinfo=timezone.utc)), "2026-10")
        for values in ({"limit": True}, {"limit": -1}, {"timezone": "bad"}, {"locale": "bad"}):
            with self.assertRaises(ValueError): EmergencyPolicy(**values)

    async def test_concurrent_duplicate_reserve_start_ack_charge_once(self):
        rid = uuid.uuid4().hex
        results = await asyncio.gather(*(self.reserve(rid) for _ in range(8)))
        self.assertTrue(all(r["status"] == "reserved" for r in results))
        self.assertEqual(await self.db.emergency_requests.count_documents({}), 1)
        starts = await asyncio.gather(*(self.state(rid, "start") for _ in range(8)))
        self.assertEqual(sum(r["can_start"] for r in starts), 1)
        await asyncio.gather(*(self.state(rid, "completed") for _ in range(8)))
        q = await server.emergency_status(self.device)
        self.assertEqual((q["used"], q["reserved"], q["remaining"]), (1, 0, 49))

    async def test_concurrent_distinct_requests_cannot_overdraw_and_failure_releases(self):
        await server.configure_emergency("device", EmergencyPolicy(limit=2), {"role": "xras"})
        ids = [uuid.uuid4().hex for _ in range(8)]
        results = await asyncio.gather(*(self.reserve(r) for r in ids), return_exceptions=True)
        self.assertEqual(sum(isinstance(r, dict) for r in results), 2)
        self.assertTrue(all(isinstance(r, dict) or isinstance(r, HTTPException) and r.status_code == 409 for r in results))
        chosen = next(rid for rid, result in zip(ids, results) if isinstance(result, dict))
        await self.state(chosen, "failed")
        current = await self.db.devices.find_one({"id": "device"}, {"_id": 0})
        self.assertEqual((await server.emergency_status(current))["remaining"], 1)
        await self.reserve()
        self.assertEqual((await server.emergency_status(current))["remaining"], 0)

    async def test_staff_tenant_other_device_activation_and_revocation(self):
        with self.assertRaises(HTTPException): await self.reserve(user={**STAFF, "customer_id": "other"})
        rid = uuid.uuid4().hex; await self.reserve(rid)
        second = await self.db.devices.find_one({"id": "second"}, {"_id": 0})
        with self.assertRaises(HTTPException) as caught: await self.state(rid, "start", second)
        self.assertEqual(caught.exception.status_code, 404)
        await self.db.users.update_one({"id": "staff"}, {"$set": {"active": False}})
        with self.assertRaises(HTTPException) as caught: await self.state(rid, "start")
        self.assertEqual(caught.exception.status_code, 403)
        await self.db.users.update_one({"id": "staff"}, {"$set": {"active": True}})
        for collection, query, field in (("devices", {"id": "device"}, "activated"), ("customers", {"id": "own"}, "active"), ("branches", {"id": "source"}, "active")):
            await self.db[collection].update_one(query, {"$set": {field: False}})
            with self.assertRaises(HTTPException): await self.reserve()
            await self.db[collection].update_one(query, {"$set": {field: True}})
        self.assertEqual((await server.emergency_status(self.device))["used"], 0)

    async def test_request_fingerprint_bound_and_xras_only_limit_change(self):
        rid = uuid.uuid4().hex; await self.reserve(rid)
        with self.assertRaises(HTTPException):
            await server.reserve_emergency(EmergencyReserve(request_id=rid, text_hash="b" * 64, locale="tr-TR"), self.device, STAFF)
        with self.assertRaises(HTTPException): await server.configure_emergency("device", EmergencyPolicy(limit=1), STAFF)
        await server.configure_emergency("device", EmergencyPolicy(limit=0), {"role": "xras"})
        with self.assertRaises(HTTPException): await self.reserve()

    async def test_month_rollover_charges_original_month_and_preserves_history(self):
        rid = uuid.uuid4().hex; await self.reserve(rid); await self.state(rid, "start")
        class November(datetime):
            @classmethod
            def now(cls, tz=None): return datetime(2026, 11, 1, tzinfo=timezone.utc)
        with patch.object(server, "datetime", November):
            self.assertEqual((await server.emergency_status(self.device))["used"], 0)
            await self.state(rid, "completed")
            self.assertEqual((await server.emergency_status(self.device))["remaining"], 50)
        self.assertEqual((await server.emergency_status(self.device))["used"], 1)
        await server.configure_emergency("device", EmergencyPolicy(limit=10, timezone="UTC"), {"role": "xras"})
        current = await self.db.devices.find_one({"id": "device"}, {"_id": 0})
        self.assertEqual((await server.emergency_status(current))["used"], 1)

    async def test_expired_reservation_uncertain_and_no_unfair_charge(self):
        rid = uuid.uuid4().hex; await self.reserve(rid)
        await self.db.emergency_requests.update_one({"request_id": rid}, {"$set": {"hold_until": previous.NOW - timedelta(seconds=1)}})
        with self.assertRaises(HTTPException): await self.state(rid, "start")
        self.assertEqual((await server.emergency_status(self.device))["remaining"], 50)
        rid2 = uuid.uuid4().hex; await self.reserve(rid2); await self.state(rid2, "start")
        await self.state(rid2, "uncertain")
        self.assertEqual((await server.emergency_status(self.device))["used"], 0)
        self.assertFalse((await self.state(rid2, "start"))["can_start"])

    async def test_ack_transaction_rollback_and_device_cleanup(self):
        from tests.test_customer_deletion_mongo import FailingDatabase
        rid = uuid.uuid4().hex; await self.reserve(rid); await self.state(rid, "start")
        with patch.object(server, "db", FailingDatabase(self.db, "emergency_months", "update_one")):
            with self.assertRaises(RuntimeError): await self.state(rid, "completed")
        self.assertEqual((await server.emergency_status(self.device))["used"], 0)
        await self.state(rid, "completed")
        await server.delete_device("device", {"role": "xras"})
        self.assertEqual(await self.db.emergency_requests.count_documents({}), 0)
        self.assertEqual(await self.db.emergency_months.count_documents({}), 0)

    async def test_normal_prepare_retry_start_duplicate_and_completion_ack(self):
        event = await self.normal(); attempt = uuid.uuid4().hex
        body = DeliveryPrepare(event_id=event["event_id"], attempt_id=attempt)
        self.assertTrue((await server.prepare_delivery("announcement", body, self.device))["prepared"])
        state = lambda phase: server.delivery_transition("announcement", DeliveryTransition(event_id=event["event_id"], attempt_id=attempt, phase=phase), self.device)
        await state("failed")
        self.assertEqual(await server.due_announcements(self.device), [])
        # A pre-start retry has a backoff and a new attempt identity.
        await self.db.broadcast_deliveries.update_one({"event_id": event["event_id"]}, {
            "$set": {"retry_after": previous.NOW - timedelta(seconds=1)}})
        self.assertEqual(len(await server.due_announcements(self.device)), 1)
        attempt = uuid.uuid4().hex
        body = DeliveryPrepare(event_id=event["event_id"], attempt_id=attempt)
        self.assertTrue((await server.prepare_delivery("announcement", body, self.device))["prepared"])
        starts = await asyncio.gather(*(state("start") for _ in range(8)))
        self.assertEqual(sum(r["can_start"] for r in starts), 1)
        await asyncio.gather(*(state("completed") for _ in range(8)))
        self.assertEqual(await server.due_announcements(self.device), [])
        record = await self.db.broadcast_deliveries.find_one({})
        self.assertEqual(record["status"], "completed")

    async def test_http_staff_auth_required_and_telemetry_remote_revision(self):
        body = {"request_id": uuid.uuid4().hex, "text_hash": "a" * 64, "locale": "tr-TR"}
        headers = {"X-Device-Key": "synthetic-key"}
        response = await self.http.post("/api/player/emergency/reserve", headers=headers, json=body)
        self.assertEqual(response.status_code, 401)
        # Scheduling uses the fixture clock; JWT validation uses the real clock.
        # Use the real clock for token creation too, without weakening expiry checks.
        with patch.object(server, "datetime", datetime):
            token = server.create_access_token("staff", STAFF["email"])
        response = await self.http.post("/api/player/emergency/reserve", headers={**headers, "Authorization": "Bearer " + token}, json=body)
        self.assertEqual(response.status_code, 200)
        await server.update_device("device", server.DeviceUpdateIn(volume=50), STAFF)
        await server.update_device("device", server.DeviceUpdateIn(volume=50), STAFF)
        current = await self.db.devices.find_one({"id": "device"}, {"_id": 0})
        self.assertEqual((await server.player_config(current))["volume_revision"], 2)
        response = await self.http.post("/api/player/heartbeat", headers=headers, json={"audio_source": "emergency", "current_track_title": "Test Track", "music_volume": 10, "applied_volume_revision": 2})
        self.assertEqual(response.status_code, 200)
        saved = await self.db.devices.find_one({"id": "device"})
        self.assertEqual((saved["audio_source"], saved["current_track_title"], saved["applied_volume_revision"]), ("emergency", "Test Track", 2))

    async def test_expired_staff_token_is_rejected_without_reservation(self):
        token = server.jwt.encode({
            "sub": "staff", "email": STAFF["email"], "type": "access", "token_version": 0,
            "exp": datetime.now(timezone.utc) - timedelta(seconds=60),
        }, server.get_jwt_secret(), algorithm=server.JWT_ALGORITHM)
        before = await self.db.emergency_requests.count_documents({})
        response = await self.http.post("/api/player/emergency/reserve", headers={
            "X-Device-Key": "synthetic-key", "Authorization": "Bearer " + token,
        }, json={"request_id": uuid.uuid4().hex, "text_hash": "a" * 64, "locale": "tr-TR"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(await self.db.emergency_requests.count_documents({}), before)


class FakeControls(ControlsContracts, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Database(); await self.prepare()


class RealControls(ControlsContracts, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        uri = os.environ.get("XRAS_TEST_MONGO_URL", "")
        parsed = urlsplit(uri)
        if parsed.scheme != "mongodb" or parsed.hostname not in ("localhost", "127.0.0.1", "::1") or parsed.username or parsed.password or "," in parsed.netloc:
            self.skipTest("Isolated loopback replica set is not configured")
        self.mongo = AsyncIOMotorClient(uri, serverSelectionTimeoutMS=3000)
        self.addCleanup(self.mongo.close)
        if not (await self.mongo.admin.command("hello")).get("isWritablePrimary"): self.skipTest("Writable replica set required")
        name = "xras_package7_test_" + uuid.uuid4().hex
        self.db = self.mongo[name]
        self.addAsyncCleanup(self.mongo.drop_database, name)
        await self.prepare()
