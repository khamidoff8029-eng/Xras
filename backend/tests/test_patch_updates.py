"""PATCH regression tests through ASGI, with in-memory database writes."""
import asyncio
import copy
import importlib.util
import json
import os
from pathlib import Path
import unittest
from unittest.mock import ANY, AsyncMock, MagicMock, patch
from tests.audit_support import Database

with patch.dict(os.environ, {"MONGO_URL": "mongodb://localhost:27017", "DB_NAME": "patch_test"}):
    spec = importlib.util.spec_from_file_location("patch_server", Path(__file__).resolve().parents[1] / "server.py")
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)


async def request(collection, payload):
    messages = []
    async def receive():
        return {"type": "http.request", "body": json.dumps(payload).encode(), "more_body": False}
    async def send(message):
        messages.append(message)
    await server.app({
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "PATCH", "scheme": "http", "path": f"/api/{collection}/doc",
        "query_string": b"", "root_path": "", "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 1), "server": ("test", 80),
    }, receive, send)
    return next(m["status"] for m in messages if m["type"] == "http.response.start")


class PatchUpdateTests(unittest.TestCase):
    def setUp(self):
        self.user = {"role": "xras", "customer_id": "own"}
        self.doc = {"id": "doc", "customer_id": "own", "name": "Old", "active": False,
                    "contact_name": "Contact", "contact_email": "old@example.com", "contact_phone": "123",
                    "city": "City", "address": "Address", "genre": "Jazz", "cover_hue": 42,
                    "track_ids": ["track"], "message_text": "Message", "duration": "01:00",
                    "language": "EN", "priority": 9, "target_branch_ids": ["branch"],
                    "target_device_ids": ["device"], "title": "Schedule", "type": "playlist",
                    "ref_id": "playlist", "start_time": "08:00", "end_time": "09:00",
                    "date": "2026-10-06", "days": ["Sal"], "branch_id": "branch",
                    "current_playlist_id": "playlist", "volume": 80, "activated": True}
        self.db = MagicMock()
        self.db.audit_events = Database().audit_events
        # PATCH shape tests use a local session simulation; atomicity/races have
        # independent rollback and opt-in real replica-set suites.
        self.db.client = Database(transactions=True).client
        lock = patch.object(server, "lock_customer_for_write", new=AsyncMock())
        lock.start()
        self.addCleanup(lock.stop)
        self.collection = MagicMock()
        self.collection.find_one = AsyncMock(side_effect=lambda *a, **k: copy.deepcopy(self.doc))
        async def update(query, change, **kwargs):
            self.doc.update(change["$set"])
            return MagicMock(matched_count=1)
        self.collection.update_one = AsyncMock(side_effect=update)
        self.collection.count_documents = AsyncMock(return_value=1)
        self.db.__getitem__.return_value = self.collection
        for name in ("customers", "branches", "tracks", "playlists", "announcements", "schedules", "users", "devices"):
            setattr(self.db, name, self.collection)
        patcher = patch.object(server, "db", self.db)
        patcher.start()
        self.addCleanup(patcher.stop)
        async def user():
            return self.user
        server.app.dependency_overrides[server.get_current_user] = user
        self.addCleanup(server.app.dependency_overrides.clear)

    def check_update(self, collection, payload, expected=None):
        before = copy.deepcopy(self.doc)
        self.assertEqual(asyncio.run(request(collection, payload)), 200)
        expected = payload if expected is None else expected
        self.assertEqual(self.doc, {**before, **expected})
        if collection in ("customers", "users"):
            self.collection.update_one.assert_awaited_with({"id": "doc"}, {"$set": expected})
        else:
            self.collection.update_one.assert_awaited_with({"id": "doc"}, {"$set": expected}, session=ANY)

    def test_only_sent_fields_all_patch_routes(self):
        for collection in ("customers", "branches", "playlists", "announcements", "schedules", "users", "devices"):
            with self.subTest(collection=collection):
                self.check_update(collection, {"active": True} if collection == "schedules" else {"name": "New"})
                self.doc["active"] = False

    def test_announcement_targets_and_active_preserved(self):
        self.check_update("announcements", {"message_text": "New message"})
        self.check_update("announcements", {"target_branch_ids": []})
        self.assertEqual(self.doc["target_device_ids"], ["device"])
        self.check_update("announcements", {"target_device_ids": [], "active": True})

    def test_schedule_targets_content_and_dates_preserved(self):
        self.check_update("schedules", {"title": "New title"})
        self.check_update("schedules", {"end_time": None, "days": []})
        self.check_update("schedules", {"target_device_ids": []})
        self.assertEqual(self.doc["target_branch_ids"], ["branch"])

    def test_playlist_tracks_preserved_and_explicitly_clearable(self):
        self.check_update("playlists", {"genre": "Pop"})
        self.check_update("playlists", {"track_ids": []})
        self.check_update("playlists", {"track_ids": ["new-track"], "active": True})

    def test_schedule_reference_uses_existing_unsent_half(self):
        self.check_update("schedules", {"ref_id": "new-playlist"})
        self.collection.count_documents.assert_awaited_with(
            {"id": {"$in": ["new-playlist"]}, "customer_id": "own"}, session=ANY)
        self.check_update("schedules", {"type": "announcement"})
        before = copy.deepcopy(self.doc)
        self.assertEqual(asyncio.run(request("schedules", {"type": "invalid"})), 400)
        self.assertEqual(self.doc, before)

    def test_explicit_invalid_references_rejected(self):
        self.collection.count_documents.return_value = 0
        for collection, payload in (("playlists", {"track_ids": ["foreign"]}),
                                    ("announcements", {"target_branch_ids": ["foreign"]}),
                                    ("schedules", {"target_device_ids": ["foreign"]})):
            with self.subTest(collection=collection):
                before = copy.deepcopy(self.doc)
                self.assertEqual(asyncio.run(request(collection, payload)), 400)
                self.assertEqual(self.doc, before)

    def test_manager_scope_and_branch_active_restriction(self):
        self.user["role"] = "manager"
        self.check_update("branches", {"city": "New city", "active": True, "customer_id": "other"}, {"city": "New city"})
        for collection in ("branches", "playlists", "announcements", "schedules", "devices"):
            with self.subTest(collection=collection):
                self.doc["customer_id"] = "other"
                self.assertEqual(asyncio.run(request(collection, {"active": True})), 404)
        for collection in ("customers", "users"):
            self.assertEqual(asyncio.run(request(collection, {"name": "New"})), 403)

    def test_empty_patch_preserves_data(self):
        for collection in ("customers", "branches", "playlists", "announcements", "schedules", "devices"):
            self.check_update(collection, {})
        self.assertEqual(asyncio.run(request("users", {})), 400)

    def test_explicit_null_required_fields_still_rejected(self):
        for collection, field in (("customers", "name"), ("branches", "name"), ("playlists", "name"),
                                  ("announcements", "name"), ("schedules", "type")):
            self.assertEqual(asyncio.run(request(collection, {field: None})), 422)

    def test_device_omitted_assignments_preserved_explicit_null_clears(self):
        self.check_update("devices", {"volume": 50}, {"volume": 50, "volume_revision": 1})
        self.check_update("devices", {"branch_id": None, "current_playlist_id": None})


if __name__ == "__main__":
    unittest.main()
