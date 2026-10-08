from tests.audit_support import FakeObjectStream, response_body
"""Audio authorization regressions through real ASGI routes with filtered mocks."""
import asyncio
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

with patch.dict(os.environ, {"MONGO_URL": "mongodb://localhost:27017", "DB_NAME": "audio_auth_test"}):
    spec = importlib.util.spec_from_file_location("audio_auth_server", Path(__file__).resolve().parents[1] / "server.py")
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)


async def request(path, headers):
    messages = []
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}
    async def send(message):
        messages.append(message)
    await server.app({
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1",
        "method": "GET", "scheme": "http", "path": path, "query_string": b"",
        "root_path": "", "headers": headers, "client": ("127.0.0.1", 1), "server": ("test", 80),
    }, receive, send)
    return next(m["status"] for m in messages if m["type"] == "http.response.start")


class AudioAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.user = {"id": "user", "role": "manager", "customer_id": "own", "active": True}
        self.db = MagicMock()
        self.db.users.find_one = AsyncMock(side_effect=lambda *a: self.user)
        self.db.devices.find_one = AsyncMock(return_value={
            "id": "device", "customer_id": "own", "branch_id": "branch", "activated": True})
        self.db.customers.find_one = AsyncMock(return_value={"id": "own", "active": True})
        self.db.branches.find_one = AsyncMock(return_value={"id": "branch", "active": True})
        self.docs = [{"id": tenant, "customer_id": tenant, "storage_path": tenant + ".mp3"}
                     for tenant in ("own", "other")]
        self.files = [{"id": tenant + "-file", "owner_id": tenant, "customer_id": tenant,
                       "storage_path": tenant + ".mp3", "owner_type": kind, "is_deleted": False}
                      for tenant in ("own", "other") for kind in ("track", "announcement")]
        def find(docs, query):
            return next((dict(d) for d in docs if all(d.get(k) == v for k, v in query.items())), None)
        self.db.__getitem__.return_value.find_one = AsyncMock(side_effect=lambda q, *a: find(self.docs, q))
        self.db.files.find_one = AsyncMock(side_effect=lambda q, *a: find(self.files, q))
        self.storage = MagicMock(return_value=(FakeObjectStream(b"audio"), "audio/mpeg"))
        self.decode = MagicMock(return_value={"sub": "user", "type": "access"})
        for patcher in (patch.object(server, "db", self.db), patch.object(server, "get_object", self.storage),
                        patch.object(server, "get_jwt_secret", return_value="test"),
                        patch.object(server.jwt, "decode", self.decode)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.token = [(b"authorization", b"Bearer test")]
        self.key = [(b"x-device-key", b"test-key")]

    def check(self, expected, headers, identifier="own"):
        for kind in ("track", "announcement"):
            with self.subTest(kind=kind, identifier=identifier):
                self.storage.reset_mock()
                self.assertEqual(asyncio.run(request(f"/api/audio/{kind}/{identifier}", headers)), expected)
                if expected != 200:
                    self.storage.assert_not_called()

    def test_xras_can_access_both_customers(self):
        self.user["role"] = "xras"
        self.user["customer_id"] = None
        self.check(200, self.token)
        self.check(200, self.token, "other")

    def test_manager_own_allowed_other_denied(self):
        self.check(200, self.token)
        self.check(404, self.token, "other")

    def test_device_own_allowed_other_denied(self):
        self.check(200, self.key)
        self.check(404, self.key, "other")

    def test_guessed_file_ids_and_missing_ids_denied(self):
        for headers in (self.token, self.key):
            for identifier in ("own-file", "other-file", "missing"):
                self.check(404, headers, identifier)
        self.assertEqual(asyncio.run(request("/api/audio/file/other-file", self.token)), 404)

    def test_file_record_must_match_customer_path_owner_and_live_state(self):
        for field, value in (("customer_id", "other"), ("storage_path", "other.mp3"),
                             ("owner_id", "other"), ("owner_type", "wrong"), ("is_deleted", True)):
            with self.subTest(field=field):
                original = [dict(f) for f in self.files]
                for f in self.files:
                    if f["owner_id"] == "own":
                        f[field] = value
                self.check(404, self.token)
                self.check(404, self.key)
                self.files = original

    def test_invalid_key_and_missing_credentials(self):
        self.db.devices.find_one.return_value = None
        self.check(401, self.key)
        self.check(401, [])

    def test_unknown_role_and_unscoped_manager_denied(self):
        for role in ("future", None):
            self.user["role"] = role
            self.check(403, self.token)
        self.user["role"] = "manager"
        self.user["customer_id"] = None
        self.check(403, self.token)

    def test_invalid_token_type_subject_and_signature(self):
        for payload in ({"sub": "user", "type": "refresh"}, {"type": "access"}):
            self.decode.return_value = payload
            self.check(401, self.token)
        self.decode.side_effect = server.jwt.InvalidTokenError("invalid")
        self.check(401, self.token)

    def test_inactive_or_missing_user_denied(self):
        self.user["active"] = False
        self.check(401, self.token)
        self.user = None
        self.check(401, self.token)


if __name__ == "__main__":
    unittest.main()
