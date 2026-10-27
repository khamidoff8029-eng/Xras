from tests.audit_support import FakeObjectStream, response_body
"""Exercise actual ASGI routes without live MongoDB/storage or startup hooks."""
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, MagicMock, patch


with patch.dict(os.environ, {"MONGO_URL": "mongodb://localhost:27017", "DB_NAME": "player_scope_test"}):
    spec = importlib.util.spec_from_file_location(
        "player_scope_server", Path(__file__).resolve().parents[1] / "server.py"
    )
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)


async def request(path, method="GET", headers=None):
    messages = []

    async def receive():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    async def send(message):
        messages.append(message)

    await server.app({
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
        "query_string": b"", "root_path": "",
        "headers": headers if headers is not None else [(b"x-device-key", b"test-key")],
        "client": ("127.0.0.1", 1234), "server": ("test", 80),
    }, receive, send)
    status = next(m["status"] for m in messages if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return status, body


class PlayerActiveScopeTests(unittest.TestCase):
    routes = (
        ("/api/player/config", "GET"),
        ("/api/player/heartbeat", "POST"),
        ("/api/player/playlist", "GET"),
        ("/api/player/announcements", "GET"),
        ("/api/audio/track/track", "GET"),
        ("/api/audio/announcement/announcement", "GET"),
    )

    def setUp(self):
        self.device = {"id": "device", "name": "Player", "customer_id": "customer",
                       "branch_id": "branch", "activated": True, "current_playlist_id": "playlist"}
        self.db = MagicMock()
        self.db.devices.find_one = AsyncMock(return_value=self.device)
        self.db.devices.update_one = AsyncMock()
        self.db.customers.find_one = AsyncMock(return_value={"active": True})
        self.db.branches.find_one = AsyncMock(return_value={"active": True})
        self.db.automation_calendars.find_one = AsyncMock(return_value=None)
        self.db.playlists.find_one = AsyncMock(return_value={
            "id": "playlist", "customer_id": "customer", "active": True, "track_ids": ["track"]})
        self.db.tracks.find.return_value.to_list = AsyncMock(return_value=[{
            "id": "track", "customer_id": "customer", "has_file": True}])
        self.db.announcements.find.return_value.to_list = AsyncMock(return_value=[{
            "id": "announcement", "customer_id": "customer", "has_file": True}])
        self.db.schedules.find.return_value.to_list = AsyncMock(return_value=[])
        self.db.files.find_one = AsyncMock(return_value={"id": "file"})
        self.db.__getitem__.return_value.find_one = AsyncMock(return_value={
            "id": "audio", "customer_id": "customer", "storage_path": "test/audio.mp3"})
        self.storage = MagicMock(return_value=(FakeObjectStream(b"audio-bytes"), "audio/mpeg"))
        for patcher in (patch.object(server, "db", self.db), patch.object(server, "get_object", self.storage)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def assert_denied_routes(self):
        for path, method in self.routes:
            with self.subTest(path=path):
                self.assertEqual(asyncio.run(request(path, method))[0], 403)
        self.db.devices.update_one.assert_not_awaited()
        self.db.playlists.find_one.assert_not_awaited()
        self.db.automation_calendars.find_one.assert_not_awaited()
        self.db.tracks.find.assert_not_called()
        self.db.announcements.find.assert_not_called()
        self.db.__getitem__.return_value.find_one.assert_not_awaited()
        self.storage.assert_not_called()

    def test_active_customer_and_branch_all_routes(self):
        for path, method in self.routes:
            with self.subTest(path=path):
                status, body = asyncio.run(request(path, method))
                self.assertEqual(status, 200)
                if "/audio/" in path:
                    self.assertEqual(body, b"audio-bytes")
                elif path.endswith("config"):
                    self.assertEqual(json.loads(body)["current_playlist_id"], "playlist")
                elif path.endswith("playlist"):
                    self.assertEqual(json.loads(body)["tracks"][0]["stream_url"], "/api/audio/track/track")
                elif path.endswith("heartbeat"):
                    self.assertTrue(json.loads(body)["ok"])
                else:
                    self.assertEqual(json.loads(body)["announcements"][0]["stream_url"],
                                     "/api/audio/announcement/announcement")
        self.db.devices.update_one.assert_awaited_once()

    def test_inactive_customer_all_routes(self):
        self.db.customers.find_one.return_value = {"active": False}
        self.assert_denied_routes()

    def test_inactive_branch_all_routes(self):
        self.db.branches.find_one.return_value = {"active": False}
        self.assert_denied_routes()

    def test_missing_customer_all_routes(self):
        self.db.customers.find_one.return_value = None
        self.assert_denied_routes()

    def test_missing_or_wrong_customer_branch_all_routes(self):
        self.db.branches.find_one.return_value = None
        self.assert_denied_routes()
        self.db.branches.find_one.assert_awaited_with(
            {"id": "branch", "customer_id": "customer"}, {"_id": 0, "id": 1, "active": 1})

    def test_unassigned_branch_preserves_player_access(self):
        self.device["branch_id"] = None
        for path, method in self.routes:
            self.assertEqual(asyncio.run(request(path, method))[0], 200)
        self.db.branches.find_one.assert_not_awaited()

    def test_legacy_missing_active_fields_preserve_access(self):
        self.db.customers.find_one.return_value = {"id": "customer"}
        self.db.branches.find_one.return_value = {"id": "branch"}
        for path, method in self.routes:
            self.assertEqual(asyncio.run(request(path, method))[0], 200)

    def test_management_and_user_audio_unaffected_by_inactive_scope(self):
        self.db.customers.find_one.return_value = {"active": False}
        self.db.branches.find_one.return_value = {"active": False}
        self.db.users.find_one = AsyncMock()
        with patch.object(server, "get_jwt_secret", return_value="test"), patch.object(
            server.jwt, "decode", return_value={"sub": "user", "type": "access"}
        ):
            for role in ("xras", "manager"):
                self.db.users.find_one.return_value = {
                    "id": "user", "name": "Test", "email": "test@example.com",
                    "role": role, "customer_id": "customer", "active": True}
                for path in ("/api/auth/me", "/api/audio/track/track", "/api/audio/announcement/announcement"):
                    with self.subTest(role=role, path=path):
                        self.assertEqual(asyncio.run(request(path, headers=[(b"authorization", b"Bearer test")]))[0], 200)
        self.db.customers.find_one.assert_not_awaited()
        self.db.branches.find_one.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
