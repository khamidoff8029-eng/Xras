"""Synthetic DB/ASGI operational, authorization, rollback and replay regressions."""
import asyncio
from datetime import datetime, timezone, timedelta
import json
import unittest
import uuid
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from starlette.responses import JSONResponse

from tests.audit_support import Database, server
from tests.test_package6_broadcast import BroadcastContracts, NOW
from tests.test_package7_controls import STAFF
from player_controls import DeliveryPrepare, DeliveryTransition
from operations import delivery_view, DeviceTelemetryIn
import operations


class OperationsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Database()
        await BroadcastContracts.prepare(self)
        await self.db.users.insert_one(STAFF.copy())

    async def event(self):
        await server.broadcast_announcement("announcement", server.BroadcastIn(request_id="package13"), STAFF)
        return (await server.due_announcements(self.device))[0]

    async def prepare(self, event, attempt=None):
        attempt = attempt or uuid.uuid4().hex
        result = await server.prepare_delivery("announcement", DeliveryPrepare(event_id=event["event_id"], attempt_id=attempt), self.device)
        return attempt, result

    async def state(self, event, attempt, phase):
        return await server.delivery_transition("announcement", DeliveryTransition(
            event_id=event["event_id"], attempt_id=attempt, phase=phase), self.device)

    async def test_concurrent_broadcast_request_creates_one_logical_publication(self):
        body = server.BroadcastIn(request_id="concurrent-request")
        results = await asyncio.gather(*(server.broadcast_announcement("announcement", body, STAFF) for _ in range(8)))
        self.assertTrue(all(result == results[0] for result in results))
        self.assertEqual(await self.db.publication_targets.count_documents({}), 1)
        self.assertEqual(sum(c == "announcements" and op == "update_one" for c, op, _ in self.db.operations), 2)
        # Fixture setup made the first announcement update; only one publication write follows.

    async def test_new_publication_fails_closed_without_transaction_support(self):
        before = await self.db.announcements.find_one({"id": "announcement"})
        with patch.object(server, "customer_transactions_supported", new=AsyncMock(return_value=False)):
            with self.assertRaises(HTTPException) as caught:
                await self.event()
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(await self.db.announcements.find_one({"id": "announcement"}), before)
        self.assertEqual(await self.db.publication_targets.count_documents({}), 0)

    async def test_manual_broadcast_identity_survives_client_timeout_past_event_window(self):
        first = await self.event()
        before = await self.db.announcements.find_one({"id": "announcement"})
        class LaterClock(datetime):
            @classmethod
            def now(cls, tz=None): return NOW + timedelta(minutes=6)
        with patch.object(server, "datetime", LaterClock):
            await server.broadcast_announcement("announcement", server.BroadcastIn(request_id="package13"), STAFF)
            self.assertEqual(await server.due_announcements(self.device), [])
        self.assertEqual(await self.db.announcements.find_one({"id": "announcement"}), before)
        self.assertEqual(await self.db.publication_targets.count_documents({}), 1)

    async def test_concurrent_request_rebinding_across_announcements_is_rejected(self):
        doc = await self.db.announcements.find_one({"id": "announcement"}, {"_id": 0})
        await self.db.announcements.insert_one({**doc, "id": "alternative"})
        body = server.BroadcastIn(request_id="shared")
        results = await asyncio.gather(*(server.broadcast_announcement(aid, body, STAFF)
            for aid in ("announcement", "alternative")), return_exceptions=True)
        self.assertEqual(sum(isinstance(r, dict) for r in results), 1)
        self.assertEqual(sum(isinstance(r, HTTPException) and r.status_code == 409 for r in results), 1)
        self.assertEqual(await self.db.publication_targets.count_documents({}), 1)

    async def test_late_retry_after_new_broadcast_does_not_restore_old_event(self):
        first = await server.broadcast_announcement("announcement", server.BroadcastIn(request_id="first"), STAFF)
        second = await server.broadcast_announcement("announcement", server.BroadcastIn(request_id="second"), STAFF)
        retried = await server.broadcast_announcement("announcement", server.BroadcastIn(request_id="first"), STAFF)
        self.assertEqual(retried, first)
        self.assertEqual((await self.db.announcements.find_one({"id": "announcement"}))["broadcast_id"], second["broadcast_id"])
        self.assertEqual(await self.db.publication_targets.count_documents({}), 2)

    async def test_lost_commit_response_retry_never_writes_a_second_publication(self):
        body = server.BroadcastIn(request_id="lost-response")
        original = server.run_customer_transaction
        async def committed_timeout(callback):
            await original(callback)
            raise RuntimeError("commit response lost")
        with patch.object(server, "run_customer_transaction", side_effect=committed_timeout):
            with self.assertRaises(RuntimeError):
                await server.broadcast_announcement("announcement", body, STAFF)
        before = await self.db.announcements.find_one({"id": "announcement"})
        result = await server.broadcast_announcement("announcement", body, STAFF)
        self.assertEqual(result["broadcast_id"], body.request_id)
        self.assertEqual(await self.db.publication_targets.count_documents({}), 1)
        self.assertEqual(await self.db.announcements.find_one({"id": "announcement"}), before)

    async def test_request_identity_is_tenant_scoped_and_cannot_be_rebound(self):
        await self.event()
        original = await self.db.announcements.find_one({"id": "announcement"}, {"_id": 0})
        await self.db.announcements.insert_one({**original, "id": "other-announcement"})
        with self.assertRaises(HTTPException) as conflict:
            await server.broadcast_announcement("other-announcement", server.BroadcastIn(request_id="package13"), STAFF)
        self.assertEqual(conflict.exception.status_code, 409)
        await self.db.customers.insert_one({"id": "other", "active": True})
        await self.db.announcements.insert_one({**original, "id": "foreign-announcement", "customer_id": "other", "target_branch_ids": []})
        with self.assertRaises(HTTPException) as denied:
            await server.broadcast_announcement("foreign-announcement", server.BroadcastIn(request_id="package13"), STAFF)
        self.assertEqual(denied.exception.status_code, 404)
        result = await server.broadcast_announcement("foreign-announcement", server.BroadcastIn(request_id="package13"), {"id": "other-manager", "role": "manager", "customer_id": "other"})
        self.assertEqual(result["broadcast_id"], "package13")
        self.assertEqual(await self.db.publication_targets.count_documents({}), 2)

    async def test_legacy_snapshot_is_reused_without_migration_or_republication(self):
        await self.event()
        doc = await self.db.publication_targets.find_one({})
        import hashlib
        legacy_id = hashlib.sha256((doc["customer_id"] + ":" + doc["event_id"]).encode()).hexdigest()
        await self.db.publication_targets.delete_one({"_id": doc["_id"]})
        doc["_id"] = legacy_id
        doc.pop("request_id", None)
        await self.db.publication_targets.insert_one(doc)
        before = await self.db.announcements.find_one({"id": "announcement"})
        await server.broadcast_announcement("announcement", server.BroadcastIn(request_id="package13"), STAFF)
        self.assertEqual(await self.db.announcements.find_one({"id": "announcement"}), before)
        self.assertEqual(await self.db.publication_targets.count_documents({}), 1)

    async def test_compact_telemetry_preserves_package7_live_fields_and_legacy_absence(self):
        fields = {"reported_volume": 75, "volume_revision": 2, "applied_volume_revision": 2,
                  "playback_state": "playing", "current_track_title": "New track", "current_track_id": "track",
                  "audio_source": "announcement"}
        await self.db.devices.update_one({"id": "device"}, {"$set": fields})
        row = (await server.device_telemetry(DeviceTelemetryIn(device_ids=["device"]), STAFF))[0]
        self.assertTrue(all(row[k] == v for k, v in fields.items()))
        await self.db.devices.insert_one({"id": "legacy", "customer_id": "own", "activated": True})
        legacy = (await server.device_telemetry(DeviceTelemetryIn(device_ids=["legacy"]), STAFF))[0]
        self.assertNotIn("reported_volume", legacy)
        self.assertEqual(legacy["status"], "offline")

    async def test_snapshot_external_ack_is_available_and_tenant_scoped(self):
        event = await self.event()
        added = {**self.device, "id": "late-device"}
        await self.db.devices.insert_one(added)
        attempt = uuid.uuid4().hex
        result = await server.prepare_delivery("announcement", DeliveryPrepare(event_id=event["event_id"], attempt_id=attempt), added)
        self.assertTrue(result["prepared"])
        for phase in ("start", "completed"):
            await server.delivery_transition("announcement", DeliveryTransition(event_id=event["event_id"], attempt_id=attempt, phase=phase), added)
        await self.db.broadcast_deliveries.insert_one({"_id": "foreign", "customer_id": "other", "announcement_id": "announcement",
            "event_id": event["event_id"], "device_id": "foreign", "status": "completed"})
        result = await server.delivery_history("announcement", STAFF, 20, 0)
        self.assertEqual([(r["device_id"], r["status"]) for r in result["records"]], [("late-device", "completed")])

    async def test_telemetry_is_bounded_read_only_tenant_scoped_and_redacted(self):
        await self.db.devices.insert_one({"id": "foreign", "customer_id": "other", "api_key": "synthetic"})
        self.db.operations.clear()
        rows = await server.device_telemetry(DeviceTelemetryIn(device_ids=["device", "foreign"]), STAFF)
        self.assertEqual([r["id"] for r in rows], ["device"])
        self.assertNotIn("api_key", json.dumps(rows))
        self.assertFalse(any(op in ("insert_one", "update_one", "update_many") for _, op, _ in self.db.operations))
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):
            DeviceTelemetryIn(device_ids=["device"] * 501)

    async def test_telemetry_http_requires_authentication_and_rejects_oversized_batch(self):
        response = await self.http.post("/api/operations/device-telemetry", json={"device_ids": ["device"]})
        self.assertEqual(response.status_code, 401)
        with patch.object(server, "datetime", datetime):
            token = server.create_access_token("staff", STAFF["email"])
        headers = {"Authorization": "Bearer " + token}
        response = await self.http.post("/api/operations/device-telemetry", json={"device_ids": ["device"] * 501}, headers=headers)
        self.assertEqual(response.status_code, 422)
        response = await self.http.post("/api/operations/device-telemetry", json={"device_ids": ["device", "foreign"]}, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.json()], ["device"])

    async def test_patch_timeout_verifies_committed_values_without_repeating_write(self):
        class UpdateBody:
            def model_dump(self, **kwargs): return {"name": "Committed name"}
        calls = []
        @operations.audited(server.__dict__, "devices", "did")
        async def update_probe(did, body, user):
            calls.append(did)
            await self.db.devices.update_one({"id": did}, {"$set": body.model_dump()})
            raise RuntimeError("lost response")
        with self.assertRaises(RuntimeError):
            await update_probe("device", UpdateBody(), STAFF)
        self.assertEqual(calls, ["device"])
        self.assertEqual((await self.db.audit_events.find_one({"action": "update_probe"}))["outcome"], "success")

    async def test_patch_verification_cannot_read_foreign_tenant_or_password(self):
        await self.db.devices.insert_one({"id": "foreign", "customer_id": "other", "name": "Changed"})
        class Body:
            def model_dump(self, **kwargs): return {"name": "Changed"}
        self.assertFalse(await operations.verify_update(server.__dict__, "devices", "foreign", Body(), STAFF))
        class SecretBody:
            def model_dump(self, **kwargs): return {"password": "synthetic"}
        self.db.operations.clear()
        self.assertFalse(await operations.verify_update(server.__dict__, "users", "staff", SecretBody(), STAFF))
        self.assertEqual(self.db.operations, [])

    async def test_denied_patch_is_not_reported_success_even_if_values_already_match(self):
        class Body:
            def model_dump(self, **kwargs): return {"name": "Test"}
        @operations.audited(server.__dict__, "devices", "did")
        async def update_denied(did, body, user):
            raise HTTPException(403, "Denied")
        with self.assertRaises(HTTPException):
            await update_denied("device", Body(), STAFF)
        self.assertEqual((await self.db.audit_events.find_one({"action": "update_denied"}))["outcome"], "failed")

    async def test_retention_and_indexes_do_not_delete_or_backfill_legacy_data(self):
        old = (NOW - timedelta(days=200)).isoformat()
        for outcome in ("success", "pending", "uncertain"):
            await self.db.audit_events.insert_one({"customer_id": "own", "outcome": outcome, "created_at": old})
        await self.event()
        before = {name: list(self.db.raw[name].find({})) for name in ("audit_events", "publication_targets")}
        await operations.ensure_indexes(server.__dict__)
        await operations.ensure_indexes(server.__dict__)
        report = await server.review_retention({"role": "xras"})
        self.assertEqual(report["audit_events"]["archive_candidates"], 1)
        for name, docs in before.items():
            self.assertEqual(list(self.db.raw[name].find({})), docs)
            for index in self.db.raw[name].list_indexes():
                self.assertNotIn("expireAfterSeconds", index)
                self.assertFalse(index.get("unique", False))
        with self.assertRaises(HTTPException):
            await server.review_retention(STAFF)

    async def test_synthetic_fleet_load_has_one_batched_delivery_count_per_request(self):
        # Local mongomock only: query-count/memory-bound regression, not Atlas capacity proof.
        self.db.raw.devices.insert_many([{**self.device, "id": "fleet-%05d" % i} for i in range(5000)])
        for i in range(20):
            self.db.raw.publication_targets.insert_one({"_id": "publication-%d" % i, "customer_id": "own",
                "announcement_id": "announcement", "event_id": "event-%d" % i,
                "device_ids": ["fleet-%05d" % j for j in range(5000)],
                "sent_at": NOW - timedelta(minutes=10), "event_expires_at": NOW - timedelta(minutes=5)})
        self.db.operations.clear()
        with patch.object(server, "readiness", new=AsyncMock(return_value=JSONResponse({"status": "ready", "checks": {}}))):
            results = await asyncio.gather(*(server.operation_status(STAFF) for _ in range(10)))
        self.assertTrue(all(r["truncated"] for r in results))
        self.assertEqual(sum(c == "broadcast_deliveries" and op == "aggregate" for c, op, _ in self.db.operations), 10)
        self.assertEqual(sum(c == "broadcast_deliveries" and op == "count_documents" for c, op, _ in self.db.operations), 0)

    async def test_unauthenticated_operation_endpoints_and_tenant_404(self):
        for path in ("/api/operations/status", "/api/operations/audit", "/api/announcements/announcement/deliveries"):
            self.assertEqual((await self.http.get(path)).status_code, 401)
        await self.db.announcements.insert_one({"id": "foreign", "customer_id": "other"})
        with self.assertRaises(HTTPException) as caught:
            await server.delivery_history("foreign", STAFF, 20, 0)
        self.assertEqual(caught.exception.status_code, 404)

    async def test_real_readiness_is_used_and_failures_are_not_reported_ready(self):
        with patch.object(server, "client", self.db.client), patch.object(server, "init_storage", return_value=None), patch.object(server, "storage_key", None), patch.object(server, "_readiness_checked", 0):
            result = await server.operation_status(STAFF)
        self.assertEqual(result["health"]["status"], "unavailable")
        self.assertTrue(result["health"]["checks"]["database"])
        self.assertFalse(result["health"]["checks"]["storage"])
        self.assertNotIn("MONGO_URL", json.dumps(result))

    async def test_observation_routes_do_not_mutate_or_replay(self):
        await self.event()
        self.db.operations.clear()
        with patch.object(server, "readiness", new=AsyncMock(return_value=JSONResponse({"status": "ready", "checks": {}}))):
            await server.operation_status(STAFF)
        await server.delivery_history("announcement", STAFF, 20, 0)
        await server.audit_history(STAFF, 20, 0)
        self.assertFalse(any(name in ("insert_one", "update_one", "update_many", "delete_one", "delete_many")
                             for _, name, _ in self.db.operations))

    async def test_alerts_isolated_and_disabled_scope_not_a_disconnect(self):
        await self.db.devices.update_one({"id": "device"}, {"$set": {"status": "online", "last_seen": (NOW - timedelta(minutes=5)).isoformat()}})
        await self.db.devices.insert_one({"id": "foreign", "customer_id": "other", "activated": True, "status": "offline", "name": "Foreign"})
        with patch.object(server, "readiness", new=AsyncMock(return_value=JSONResponse({"status": "ready", "checks": {"database": True}}))):
            status = await server.operation_status(STAFF)
            self.assertIn("device", [a.get("device_id") for a in status["alerts"]])
            self.assertNotIn("Foreign", json.dumps(status))
            await self.db.customers.update_one({"id": "own"}, {"$set": {"active": False}})
            status = await server.operation_status(STAFF)
            self.assertNotIn("device", [a.get("device_id") for a in status["alerts"]])

    async def test_sent_is_not_completed_and_target_snapshot_is_idempotent(self):
        event = await self.event()
        await self.db.devices.insert_one({"id": "new", "customer_id": "own", "branch_id": "source", "activated": True})
        await self.event()
        self.assertEqual(await self.db.publication_targets.count_documents({}), 1)
        report = await server.delivery_history("announcement", STAFF, 20, 0)
        rows = report["latest_publication"]["rows"]
        self.assertEqual([(r["device_id"], r["status"]) for r in rows], [("device", "sent")])
        attempt, result = await self.prepare(event)
        self.assertTrue(result["prepared"])
        self.assertEqual((await server.delivery_history("announcement", STAFF, 20, 0))["records"][0]["status"], "prepared")
        await self.state(event, attempt, "start")
        self.assertEqual((await server.delivery_history("announcement", STAFF, 20, 0))["records"][0]["status"], "started")
        await self.state(event, attempt, "completed")
        self.assertEqual((await server.delivery_history("announcement", STAFF, 20, 0))["records"][0]["status"], "completed")

    async def test_target_snapshot_identity_includes_tenant_even_if_event_ids_collide(self):
        await self.event()
        own = await self.db.announcements.find_one({"id": "announcement"})
        await operations.capture_targets(server.__dict__, {**own, "customer_id": "other"})
        self.assertEqual(await self.db.publication_targets.count_documents({}), 2)
        result = await server.delivery_history("announcement", STAFF, 20, 0)
        self.assertEqual(result["latest_publication"]["total"], 1)

    async def test_duplicate_prepare_does_not_extend_hold_or_consume_attempt(self):
        event = await self.event()
        attempt, _ = await self.prepare(event)
        original = await self.db.broadcast_deliveries.find_one({})
        results = await asyncio.gather(*(self.prepare(event, attempt) for _ in range(5)))
        self.assertTrue(all(r[1]["prepared"] for r in results))
        saved = await self.db.broadcast_deliveries.find_one({})
        self.assertEqual((saved["attempts"], saved["hold_until"]), (1, original["hold_until"]))

    async def test_only_three_pre_start_retries_with_backoff_and_terminal_failure(self):
        event = await self.event()
        for number in range(1, 4):
            attempt, result = await self.prepare(event)
            self.assertTrue(result["prepared"])
            state = await self.state(event, attempt, "failed")
            record = await self.db.broadcast_deliveries.find_one({})
            self.assertEqual(record["attempts"], number)
            self.assertEqual(state["status"], "retryable" if number < 3 else "failed")
            self.assertFalse((await self.prepare(event))[1]["prepared"])
            self.assertEqual(await server.due_announcements(self.device), [])
            if number < 3:
                self.assertEqual((record["retry_after"] - NOW).total_seconds(), 5 if number == 1 else 15)
                await self.db.broadcast_deliveries.update_one({"_id": record["_id"]}, {"$set": {"retry_after": NOW - timedelta(seconds=1)}})
        self.assertFalse((await self.prepare(event))[1]["prepared"])

    async def test_concurrent_different_prepares_only_one_owner(self):
        event = await self.event()
        results = await asyncio.gather(*(self.prepare(event) for _ in range(6)))
        self.assertEqual(sum(r[1]["prepared"] for r in results), 1)
        self.assertEqual((await self.db.broadcast_deliveries.find_one({}))["attempts"], 1)

    async def test_failed_ack_replay_preserves_backoff_and_attempt_count(self):
        event = await self.event()
        attempt, _ = await self.prepare(event)
        await self.state(event, attempt, "failed")
        original = await self.db.broadcast_deliveries.find_one({})
        await asyncio.gather(*(self.state(event, attempt, "failed") for _ in range(5)))
        saved = await self.db.broadcast_deliveries.find_one({})
        self.assertEqual((saved["status"], saved["attempts"], saved["retry_after"]),
                         ("retryable", 1, original["retry_after"]))

    async def test_started_uncertain_or_failed_is_never_replayed(self):
        event = await self.event()
        attempt, _ = await self.prepare(event)
        await self.state(event, attempt, "start")
        await self.state(event, attempt, "uncertain")
        self.assertFalse((await self.prepare(event))[1]["prepared"])
        self.assertEqual(await server.due_announcements(self.device), [])
        view = delivery_view({"_id": "d", "device_id": "device", "announcement_id": "a", "event_id": "e",
                              "status": "started", "ack_at": NOW}, NOW + timedelta(minutes=13))
        self.assertEqual(view["status"], "uncertain")
        self.assertFalse(view["retryable"])

    async def test_legacy_claim_is_uncertain_and_retains_deduplication(self):
        event = await self.event()
        await server.claim_announcement("announcement", server.AnnouncementClaimIn(event_id=event["event_id"]), self.device)
        report = await server.delivery_history("announcement", STAFF, 20, 0)
        self.assertEqual(report["records"][0]["status"], "uncertain")
        self.assertFalse((await self.prepare(event))[1]["prepared"])

    async def test_missing_device_ack_after_publication_expiry_is_an_alert(self):
        await self.event()
        await self.db.publication_targets.update_many({}, {"$set": {"event_expires_at": NOW - timedelta(seconds=1)}})
        with patch.object(server, "readiness", new=AsyncMock(return_value=JSONResponse({"status": "ready", "checks": {}}))):
            result = await server.operation_status(STAFF)
        self.assertTrue(any(a.get("status") == "expired" and a.get("missing_devices") == 1 for a in result["alerts"]))

    async def test_ack_retention_expiry_is_not_reported_as_a_new_delivery_failure(self):
        await self.event()
        await self.db.publication_targets.update_many({}, {"$set": {
            "sent_at": NOW - timedelta(days=31), "event_expires_at": NOW - timedelta(days=31)}})
        result = await server.delivery_history("announcement", STAFF, 20, 0)
        self.assertEqual(result["latest_publication"]["rows"][0]["status"], "unavailable")

    async def test_audit_success_tenant_read_and_secret_redaction(self):
        await server.update_device("device", server.DeviceUpdateIn(volume=31), STAFF)
        await self.db.audit_events.insert_one({"customer_id": "other", "action": "foreign", "created_at": "2026-10-09", "password": "synthetic-secret"})
        records = await server.audit_history(STAFF, 50, 0)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["outcome"], "success")
        self.assertNotIn("api_key", json.dumps(records))
        self.assertNotIn("synthetic-secret", json.dumps(await server.audit_history({"role": "xras"}, 50, 0)))

    async def test_audit_intent_failure_rolls_back_without_business_mutation(self):
        before = await self.db.devices.find_one({"id": "device"})
        self.db.fail_operation = ("audit_events", "insert_one")
        with self.assertRaises(HTTPException) as caught:
            await server.update_device("device", server.DeviceUpdateIn(volume=31), STAFF)
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(await self.db.devices.find_one({"id": "device"}), before)

    async def test_nontransactional_audit_finalization_failure_leaves_pending_intent(self):
        self.db.fail_operation = ("audit_events", "update_one")
        result = await server.update_user("staff", server.UserUpdateIn(name="Changed"), {"id": "xras", "role": "xras"})
        self.assertEqual(result["name"], "Changed")
        self.assertEqual((await self.db.audit_events.find_one({}))["outcome"], "pending")

    async def test_target_capture_failure_rolls_back_broadcast(self):
        before = await self.db.announcements.find_one({"id": "announcement"})
        self.db.fail_operation = ("publication_targets", "update_one")
        with self.assertRaises(RuntimeError):
            await self.event()
        self.assertEqual(await self.db.announcements.find_one({"id": "announcement"}), before)

    async def test_audit_http_paging_and_invalid_role(self):
        with patch.object(server, "datetime", datetime):
            token = server.create_access_token("staff", STAFF["email"])
        headers = {"Authorization": "Bearer " + token}
        self.assertEqual((await self.http.get("/api/operations/audit?limit=101", headers=headers)).status_code, 422)
        self.assertEqual((await self.http.get("/api/operations/audit?limit=1", headers=headers)).status_code, 200)
        await self.db.users.update_one({"id": "staff"}, {"$set": {"role": "other"}})
        self.assertEqual((await self.http.get("/api/operations/status", headers=headers)).status_code, 403)

    async def test_scheduled_ack_history_available_without_manual_snapshot(self):
        await self.db.schedules.insert_one({"id": "s", "customer_id": "own", "type": "announcement", "ref_id": "announcement",
            "active": True, "start_time": "12:00", "timezone": "Europe/Istanbul", "target_branch_ids": ["source"]})
        event = (await server.due_announcements(self.device))[0]
        attempt, _ = await self.prepare(event)
        await self.state(event, attempt, "start")
        report = await server.delivery_history("announcement", STAFF, 20, 0)
        self.assertIsNone(report["latest_publication"])
        self.assertEqual(report["records"][0]["status"], "started")
