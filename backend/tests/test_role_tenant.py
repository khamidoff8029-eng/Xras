"""Local role/tenant regressions; no live database, storage or startup hooks."""
import asyncio
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from tests.audit_support import Database

from fastapi import HTTPException
from starlette.requests import Request


with patch.dict(os.environ, {
    "MONGO_URL": "mongodb://localhost:27017",
    "DB_NAME": "role_tenant_test",
    "JWT_SECRET": "local-test-secret-only",
}):
    spec = importlib.util.spec_from_file_location(
        "role_tenant_server", Path(__file__).resolve().parents[1] / "server.py"
    )
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)


class RoleTenantTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(server, "customer_transactions_supported", new=AsyncMock(return_value=False))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.db = MagicMock()
        self.db.audit_events = Database().audit_events
        self.db.users.find_one = AsyncMock()
        self.db.customers.find_one = AsyncMock(return_value={"id": "customer"})
        self.collection = MagicMock()
        self.collection.find_one = AsyncMock()
        self.db.__getitem__.return_value = self.collection
        self.db.tracks.insert_one = AsyncMock()
        self.db.tracks.find.return_value.to_list = AsyncMock(return_value=[])
        self.db.tracks.find.return_value.sort.return_value = self.db.tracks.find.return_value
        self.db.tracks.find.return_value.skip.return_value = self.db.tracks.find.return_value
        self.db.devices.update_one = AsyncMock()
        self.patcher = patch.object(server, "db", self.db)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def status(self, expected, func, *args, **kwargs):
        with self.assertRaises(HTTPException) as caught:
            result = func(*args, **kwargs)
            if asyncio.iscoroutine(result):
                asyncio.run(result)
        self.assertEqual(caught.exception.status_code, expected)

    def test_current_user_roles_from_database(self):
        request = Request({"type": "http", "headers": [(b"authorization", b"Bearer test")]})
        with patch.object(server, "get_jwt_secret", return_value="local-test-secret-only"), patch.object(
            server.jwt, "decode", return_value={"sub": "user", "type": "access"}
        ):
            for role in ("xras", "manager", "future", None):
                with self.subTest(role=role):
                    user = {"id": "user", "role": role, "customer_id": "own"}
                    self.db.users.find_one.return_value = user
                    if role in ("xras", "manager"):
                        self.assertEqual(asyncio.run(server.get_current_user(request)), user)
                    else:
                        self.status(403, server.get_current_user, request)
            self.db.users.find_one.return_value = {"id": "user"}
            self.status(403, server.get_current_user, request)

    def test_require_xras(self):
        self.assertEqual(server.require_xras({"role": "xras"}), {"role": "xras"})
        for user in ({"role": "manager"}, {"role": "future"}, {}):
            self.status(403, server.require_xras, user)

    def test_queries_and_customer_resolution(self):
        extra = {"customer_id": "other", "active": True}
        self.assertEqual(server.tenant_query({"role": "xras"}, extra), extra)
        self.assertEqual(server.tenant_query({"role": "xras"}), {})
        manager = {"role": "manager", "customer_id": "own"}
        self.assertEqual(server.tenant_query(manager, extra), {"customer_id": "own", "active": True})
        self.assertEqual(extra["customer_id"], "other")
        self.assertEqual(server.resolve_customer_id(manager, "other"), "own")
        self.assertEqual(server.resolve_customer_id(manager, None), "own")
        self.assertEqual(server.resolve_customer_id({"role": "xras"}, "other"), "other")
        self.status(400, server.resolve_customer_id, {"role": "xras"}, None)
        for user in ({"role": "future", "customer_id": "own"}, {}, {"role": "manager"}):
            self.status(403, server.tenant_query, user, extra)
            self.status(403, server.resolve_customer_id, user, "other")

    def test_document_access_all_managed_collections(self):
        manager = {"role": "manager", "customer_id": "own"}
        for name in ("branches", "devices", "tracks", "playlists", "announcements", "schedules"):
            with self.subTest(collection=name):
                for customer in ("own", "other"):
                    doc = {"id": "doc", "customer_id": customer}
                    self.collection.find_one.return_value = doc
                    self.assertEqual(asyncio.run(server.get_tenant_doc(name, "doc", {"role": "xras"})), doc)
                    if customer == "own":
                        self.assertEqual(asyncio.run(server.get_tenant_doc(name, "doc", manager)), doc)
                    else:
                        self.status(404, server.get_tenant_doc, name, "doc", manager)
                self.collection.find_one.return_value = None
                self.status(404, server.get_tenant_doc, name, "missing", manager)
                for user in ({"role": "future", "customer_id": "own"}, {}):
                    self.collection.find_one.reset_mock()
                    self.status(403, server.get_tenant_doc, name, "doc", user)
                    self.collection.find_one.assert_not_awaited()
                self.collection.find_one.return_value = {"id": "doc", "customer_id": "own"}
                self.status(403, server.get_tenant_doc, name, "doc", {"role": "manager"})

    def test_list_and_create_endpoints_scope(self):
        for role, customer in (("xras", "other"), ("manager", "own")):
            user = {"role": role, "customer_id": "own"}
            asyncio.run(server.list_tracks(customer_id="other", user=user))
            self.db.tracks.find.assert_called_with({"customer_id": customer}, {"_id": 0})
            doc = asyncio.run(server.create_track(server.TrackIn(title="test", customer_id="other"), user))
            self.assertEqual(doc["customer_id"], customer)
        self.db.tracks.insert_one.reset_mock()
        self.db.tracks.find.reset_mock()
        unknown = {"role": "future", "customer_id": "own"}
        self.status(403, server.list_tracks, customer_id="other", user=unknown)
        self.status(403, server.create_track, server.TrackIn(title="test", customer_id="other"), unknown)
        self.db.tracks.insert_one.assert_not_awaited()
        self.db.tracks.find.assert_not_called()

    def test_key_rotation_denied_before_write(self):
        self.collection.find_one.return_value = {"id": "device", "customer_id": "other"}
        self.status(404, server.rotate_device_key, "device", {"role": "manager", "customer_id": "own"})
        self.status(403, server.rotate_device_key, "device", {"role": "future"})
        self.db.devices.update_one.assert_not_awaited()
        result = asyncio.run(server.rotate_device_key("device", {"role": "xras"}))
        self.assertEqual(result["id"], "device")
        self.db.devices.update_one.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
