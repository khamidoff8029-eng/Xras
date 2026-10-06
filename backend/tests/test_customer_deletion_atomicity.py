"""Customer deletion regression tests; rollback is simulated, not real MongoDB."""
import asyncio
import copy
from io import BytesIO
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException, UploadFile
from pymongo.errors import OperationFailure
from tests.audit_support import Database, server, wav_bytes


class CustomerDeletionAtomicityTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(transactions=True)
        patcher = patch.object(server, "db", self.db)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.xras = {"role": "xras"}
        for cid in ("own", "other"):
            self.db.raw.customers.insert_one({"id": cid, "active": True})
            for collection in ("branches", "tracks", "playlists", "announcements", "schedules", "files"):
                self.db.raw[collection].insert_one({"id": collection + cid, "customer_id": cid, "is_deleted": False})
            self.db.raw.users.insert_one({"id": "manager" + cid, "customer_id": cid,
                                          "role": "manager", "email": cid + "@example.com"})
            self.db.raw.login_attempts.insert_one({"identifier": cid + "@example.com", "count": 1})

    def snapshot(self):
        return {name: sorted((copy.deepcopy(d) for d in self.db.raw[name].find()), key=lambda d: str(d["_id"]))
                for name in self.db.raw.list_collection_names()}

    def test_success_is_tenant_scoped_and_every_cascade_write_has_session(self):
        before_other = {name: list(self.db.raw[name].find({"customer_id": "other"}))
                        for name in self.db.raw.list_collection_names()}
        self.assertEqual(asyncio.run(server.delete_customer("own", self.xras)), {"ok": True})
        for name in ("branches", "tracks", "playlists", "announcements", "schedules", "users"):
            self.assertEqual(self.db.raw[name].count_documents({"customer_id": "own"}), 0)
        self.assertIsNone(self.db.raw.customers.find_one({"id": "own"}))
        self.assertTrue(self.db.raw.files.find_one({"customer_id": "own"})["is_deleted"])
        self.assertIsNone(self.db.raw.login_attempts.find_one({"identifier": "own@example.com"}))
        self.assertIsNotNone(self.db.raw.login_attempts.find_one({"identifier": "other@example.com"}))
        for name, docs in before_other.items():
            self.assertEqual(list(self.db.raw[name].find({"customer_id": "other"})), docs)
        writes = [op for op in self.db.operations if op[1] in ("update_one", "update_many", "delete_one", "delete_many")]
        self.assertTrue(writes)
        self.assertTrue(all(op[2] is not None for op in writes))
        self.assertEqual(len({id(op[2]) for op in writes}), 1)

    def test_failure_at_every_cascade_step_rolls_back_every_record(self):
        failures = [("files", "update_many"), ("branches", "delete_many"),
                    *((name, "delete_many") for name in ("tracks", "playlists", "announcements", "schedules", "users", "login_attempts")),
                    ("customers", "delete_one")]
        before = self.snapshot()
        for operation in failures:
            with self.subTest(operation=operation):
                self.db.fail_operation = operation
                with self.assertRaises(RuntimeError):
                    asyncio.run(server.delete_customer("own", self.xras))
                self.assertEqual(self.snapshot(), before)

    def test_existing_device_conflict_rolls_back_customer_lock(self):
        self.db.raw.devices.insert_one({"id": "device", "customer_id": "own"})
        before = self.snapshot()
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(server.delete_customer("own", self.xras))
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(self.snapshot(), before)

    def test_standalone_refuses_delete_without_any_write(self):
        self.db.client.transactions = False
        before = self.snapshot()
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(server.delete_customer("own", self.xras))
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(any(op[1].startswith(("update", "delete")) for op in self.db.operations))
        doc = asyncio.run(server.create_track(server.TrackIn(title="Normal", customer_id="own"), self.xras))
        self.assertEqual(doc["customer_id"], "own")

    def test_unsupported_transaction_command_is_reported_as_503(self):
        before = self.snapshot()
        with patch.object(self.db.client, "start_session", new=AsyncMock(side_effect=OperationFailure("unsupported", code=20))):
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(server.delete_customer("own", self.xras))
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(self.snapshot(), before)

    def test_late_child_insert_after_delete_is_rejected_for_every_collection(self):
        asyncio.run(server.delete_customer("own", self.xras))
        for collection in ("branches", "devices", "tracks", "playlists", "announcements", "schedules", "files", "users"):
            with self.subTest(collection=collection):
                with self.assertRaises(HTTPException) as caught:
                    asyncio.run(server.insert_customer_document(collection, {"id": "late", "customer_id": "own"}))
                self.assertEqual(caught.exception.status_code, 404)
                self.assertIsNone(self.db.raw[collection].find_one({"id": "late"}))

    def test_child_insert_failure_rolls_back_parent_write(self):
        before = self.snapshot()
        self.db.fail_operation = ("tracks", "insert_one")
        with self.assertRaises(RuntimeError):
            asyncio.run(server.insert_customer_document("tracks", {"id": "new", "customer_id": "own"}))
        self.assertEqual(self.snapshot(), before)

    def test_device_create_delete_race_cannot_leave_orphan(self):
        async def run():
            return await asyncio.gather(server.create_device(server.DeviceIn(name="Player", customer_id="own"), self.xras),
                                        server.delete_customer("own", self.xras), return_exceptions=True)
        results = asyncio.run(run())
        customer = self.db.raw.customers.find_one({"id": "own"})
        if customer is None:
            self.assertEqual(self.db.raw.devices.count_documents({"customer_id": "own"}), 0)
            self.assertTrue(any(isinstance(r, HTTPException) and r.status_code == 404 for r in results))
        else:
            self.assertEqual(self.db.raw.devices.count_documents({"customer_id": "own"}), 1)
            self.assertTrue(any(isinstance(r, HTTPException) and r.status_code == 409 for r in results))

    def test_file_registration_after_customer_deleted_leaves_no_live_db_file(self):
        def upload(path, data, mime):
            # Model a committed deletion between the storage upload and file registration.
            self.db.raw.customers.delete_one({"id": "own"})
            return {"path": path, "size": len(data)}
        with patch.object(server, "put_object", side_effect=upload):
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(server.save_audio_upload(UploadFile(filename="tone.wav", file=BytesIO(wav_bytes())), "own", "track", "new-track"))
        self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(self.db.raw.files.count_documents({"owner_id": "new-track"}), 0)

    def test_manager_and_unknown_role_cannot_delete_customer(self):
        for role in ("manager", "future"):
            with self.assertRaises(HTTPException) as caught:
                server.require_xras({"role": role, "customer_id": "own"})
            self.assertEqual(caught.exception.status_code, 403)
