import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from tests.audit_support import Database, server


class ReferenceIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(transactions=True)
        patcher = patch.object(server, "db", self.db)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.manager = {"role": "manager", "customer_id": "own"}
        self.xras = {"role": "xras"}
        for cid in ("own", "other"):
            self.db.raw.customers.insert_one({"id": cid, "active": True})
            self.db.raw.branches.insert_one({"id": cid + "-branch", "customer_id": cid})

    def test_create_branch_requires_customer_and_stamps_manager_scope(self):
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(server.create_branch(server.BranchIn(name="Branch", customer_id="missing"), self.xras))
        self.assertEqual(caught.exception.status_code, 404)
        doc = asyncio.run(server.create_branch(server.BranchIn(name="Branch", customer_id="other"), self.manager))
        self.assertEqual(doc["customer_id"], "own")
        self.db.raw.customers.delete_one({"id": "own"})
        with self.assertRaises(HTTPException):
            asyncio.run(server.create_branch(server.BranchIn(name="Branch"), self.manager))

    def test_create_device_requires_customer_and_same_customer_branch(self):
        for customer, branch in (("missing", None), ("own", "other-branch"), ("own", "missing")):
            with self.assertRaises(HTTPException):
                asyncio.run(server.create_device(server.DeviceIn(name="Device", customer_id=customer, branch_id=branch), self.xras))
        doc = asyncio.run(server.create_device(server.DeviceIn(name="Device", customer_id="other", branch_id="own-branch"), self.manager))
        self.assertEqual(doc["customer_id"], "own")

    def test_create_and_upload_track_require_customer_before_storage(self):
        for user in (self.xras, {"role": "manager", "customer_id": "missing"}):
            with self.assertRaises(HTTPException):
                asyncio.run(server.create_track(server.TrackIn(title="Track", customer_id="missing"), user))
            with patch.object(server, "save_audio_upload", new_callable=AsyncMock) as save:
                with self.assertRaises(HTTPException):
                    asyncio.run(server.upload_track(file=None, title="Track", artist="", duration="", customer_id="missing", user=user))
                save.assert_not_awaited()
        doc = asyncio.run(server.create_track(server.TrackIn(title="Track", customer_id="other"), self.manager))
        self.assertEqual(doc["customer_id"], "own")

    def test_customer_delete_cleans_owned_records_only(self):
        for name in ("playlists", "tracks", "announcements", "schedules", "files", "users"):
            for cid in ("own", "other"):
                self.db.raw[name].insert_one({"id": name + cid, "customer_id": cid, "role": "manager",
                                               "email": cid + "@example.com", "is_deleted": False})
        asyncio.run(server.delete_customer("own", self.xras))
        self.assertIsNone(self.db.raw.customers.find_one({"id": "own"}))
        for name in ("branches", "playlists", "tracks", "announcements", "schedules", "users"):
            self.assertEqual(self.db.raw[name].count_documents({"customer_id": "own"}), 0)
            self.assertEqual(self.db.raw[name].count_documents({"customer_id": "other"}), 1)
        self.assertTrue(self.db.raw.files.find_one({"customer_id": "own"})["is_deleted"])
        self.assertFalse(self.db.raw.files.find_one({"customer_id": "other"})["is_deleted"])

    def test_customer_delete_with_device_keeps_existing_conflict_behavior(self):
        self.db.raw.devices.insert_one({"id": "device", "customer_id": "own"})
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(server.delete_customer("own", self.xras))
        self.assertEqual(caught.exception.status_code, 409)
        self.assertIsNotNone(self.db.raw.customers.find_one({"id": "own"}))

    def test_branch_and_device_delete_remove_targets_without_broadcast(self):
        for kind, field, target in (("branches", "target_branch_ids", "own-branch"),
                                    ("devices", "target_device_ids", "own-device")):
            if kind == "devices":
                self.db.raw.devices.insert_one({"id": target, "customer_id": "own"})
            for name in ("announcements", "schedules"):
                self.db.raw[name].insert_many([
                    {"id": kind + "last", "customer_id": "own", field: [target], "active": True},
                    {"id": kind + "multi", "customer_id": "own", field: [target, "remaining"], "active": True},
                    {"id": kind + "other", "customer_id": "other", field: [target], "active": True},
                    {"id": kind + "global", "customer_id": "own", field: [], "active": True},
                ])
            asyncio.run((server.delete_branch if kind == "branches" else server.delete_device)(target, self.manager))
            for name in ("announcements", "schedules"):
                self.assertFalse(self.db.raw[name].find_one({"id": kind + "last"})["active"])
                multi = self.db.raw[name].find_one({"id": kind + "multi"})
                self.assertEqual(multi[field], ["remaining"])
                self.assertTrue(multi["active"])
                self.assertEqual(self.db.raw[name].find_one({"id": kind + "other"})[field], [target])
                self.assertTrue(self.db.raw[name].find_one({"id": kind + "global"})["active"])

    def test_cross_tenant_delete_denied(self):
        self.db.raw.devices.insert_one({"id": "other-device", "customer_id": "other"})
        for func, target in ((server.delete_branch, "other-branch"), (server.delete_device, "other-device")):
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(func(target, self.manager))
            self.assertEqual(caught.exception.status_code, 404)

    def test_cleanup_failure_keeps_parent_for_retry(self):
        with patch.object(server, "remove_target_reference", side_effect=RuntimeError("cleanup failed")):
            with self.assertRaises(RuntimeError):
                asyncio.run(server.delete_branch("own-branch", self.manager))
        self.assertIsNotNone(self.db.raw.branches.find_one({"id": "own-branch"}))

    def test_device_unique_index_enforces_concurrent_create_and_update(self):
        self.db.raw.devices.create_index("branch_id", unique=True,
                                        partialFilterExpression={"branch_id": {"$type": "string", "$gt": ""}})
        async def create():
            return await asyncio.gather(*(server.create_device(server.DeviceIn(name="Device", branch_id="own-branch"), self.manager)
                                          for _ in range(2)), return_exceptions=True)
        results = asyncio.run(create())
        self.assertEqual(sum(isinstance(r, dict) for r in results), 1)
        self.assertEqual(sum(isinstance(r, HTTPException) and r.status_code == 409 for r in results), 1)
        self.assertEqual(self.db.raw.devices.count_documents({"branch_id": "own-branch"}), 1)
        for _ in range(2):
            asyncio.run(server.create_device(server.DeviceIn(name="Unassigned"), self.manager))
        unassigned = self.db.raw.devices.find_one({"branch_id": None})
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(server.update_device(unassigned["id"], server.DeviceUpdateIn(branch_id="own-branch"), self.manager))
        self.assertEqual(caught.exception.status_code, 409)

    def test_seed_duplicate_branches_fails_without_mutating_devices(self):
        from pymongo.errors import DuplicateKeyError
        import os
        self.db.raw.devices.insert_many([{"id": "a", "branch_id": "own-branch"}, {"id": "b", "branch_id": "own-branch"}])
        with patch.dict(os.environ, {"ADMIN_EMAIL": "admin@example.com", "ADMIN_PASSWORD": "password"}):
            with self.assertRaises(DuplicateKeyError):
                asyncio.run(server.seed())
        self.assertEqual(self.db.raw.devices.count_documents({}), 2)

    def test_concurrent_device_branch_updates_enforced_by_index(self):
        self.db.raw.devices.create_index("branch_id", unique=True,
                                        partialFilterExpression={"branch_id": {"$type": "string", "$gt": ""}})
        self.db.raw.devices.insert_many([{"id": "a", "customer_id": "own"}, {"id": "b", "customer_id": "own"}])
        async def update():
            return await asyncio.gather(*(server.update_device(
                did, server.DeviceUpdateIn(branch_id="own-branch"), self.manager) for did in ("a", "b")),
                return_exceptions=True)
        results = asyncio.run(update())
        self.assertEqual(sum(isinstance(r, dict) for r in results), 1)
        self.assertEqual(sum(isinstance(r, HTTPException) and r.status_code == 409 for r in results), 1)

    def test_customer_cleanup_failure_retains_parent_for_retry(self):
        with patch.object(self.db, "files") as files:
            files.update_many = AsyncMock(side_effect=RuntimeError("cleanup failed"))
            with self.assertRaises(RuntimeError):
                asyncio.run(server.delete_customer("own", self.xras))
        self.assertIsNotNone(self.db.raw.customers.find_one({"id": "own"}))
        self.assertIsNotNone(self.db.raw.branches.find_one({"id": "own-branch"}))
