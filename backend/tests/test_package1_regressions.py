"""Package 1 boundaries, session revocation and merged PATCH timing; no live services."""
import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pydantic import ValidationError
from fastapi import HTTPException
from tests.audit_support import Database, server


class ValidationTests(unittest.TestCase):
    def test_volume_boundaries_both_models(self):
        for model in (server.DeviceIn, server.DeviceUpdateIn):
            for value in (0, 100):
                self.assertEqual(model(name="Test", volume=value).volume, value)
            for value in (-1, 101, -(10**30), 10**30):
                with self.subTest(model=model.__name__, value=value), self.assertRaises(ValidationError):
                    model(name="Test", volume=value)

    def test_password_policy_unicode_and_byte_boundaries(self):
        for password in ("", " " * 8, "short", "a" * 73, "ü" * 37):
            for model in (server.ManagerIn, server.UserUpdateIn):
                with self.subTest(model=model.__name__, length=len(password)), self.assertRaises(ValidationError):
                    model(name="Test", email="test@example.invalid", customer_id="own", password=password)
        for password in ("abcdefgh", "a" * 72, "ü" * 36, "🔐" * 18):
            self.assertEqual(server.UserUpdateIn(password=password).password, password)
        # Login retains compatibility with existing shorter or long historical hashes.
        self.assertEqual(server.LoginIn(email="test@example.invalid", password="old").password, "old")
        self.assertIsNone(server.UserUpdateIn(name="Test").password)

    def test_schedule_field_boundaries(self):
        base = dict(title="Test", type="playlist", ref_id="p", start_time="00:00")
        for changes in ({"start_time": "99:99"}, {"start_time": "8:00"},
                        {"end_time": "24:00"}, {"date": "2026-02-30"},
                        {"date": "2026-2-01"}, {"days": ["Monday"]}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                server.ScheduleIn(**{**base, **changes})
        self.assertEqual(server.ScheduleIn(**base, end_time="23:59", date="2028-02-29").end_time, "23:59")
        self.assertEqual(server.ScheduleIn(**base, days=["Pzt", "Pzt"]).days, ["Pzt"])


class SessionAndWriteTests(unittest.TestCase):
    def setUp(self):
        self.db = Database()
        for patcher in (patch.object(server, "db", self.db),
                        patch.object(server, "get_jwt_secret", return_value="synthetic-only-test-signing-key-32-bytes")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.db.raw.customers.insert_one({"id": "own", "active": True})
        self.db.raw.playlists.insert_one({"id": "p", "customer_id": "own"})
        self.user = {"id": "u", "email": "test@example.invalid", "name": "Test", "role": "manager",
                     "customer_id": "own", "active": True, "password_hash": server.hash_password("old")}
        self.db.raw.users.insert_one(dict(self.user))

    def request(self, token):
        return SimpleNamespace(headers={"Authorization": "Bearer " + token})

    def test_password_change_revokes_management_and_audio_tokens_and_new_login_works(self):
        async def run():
            # Original token with no version and original DB document with no field.
            legacy = server.jwt.encode({"sub": "u", "type": "access", "exp": 4102444800},
                                       server.get_jwt_secret(), algorithm=server.JWT_ALGORITHM)
            token = (await server.login(server.LoginIn(email=self.user["email"], password="old"), None))["access_token"]
            self.assertEqual((await server.get_current_user(self.request(legacy)))["id"], "u")
            await server.update_user("u", server.UserUpdateIn(password="new-password"), {"role": "xras", "id": "test-central-admin"})
            for old in (legacy, token):
                for authenticate in (server.get_current_user, server.get_audio_principal):
                    with self.assertRaises(HTTPException) as caught:
                        await authenticate(self.request(old))
                    self.assertEqual(caught.exception.status_code, 401)
            fresh = (await server.login(server.LoginIn(email=self.user["email"], password="new-password"), None))["access_token"]
            self.assertEqual((await server.get_current_user(self.request(fresh)))["role"], "manager")
            self.assertEqual((await server.get_audio_principal(self.request(fresh)))["customer_id"], "own")
            await server.update_user("u", server.UserUpdateIn(name="Renamed"), {"role": "xras", "id": "test-central-admin"})
            self.assertEqual((await server.get_current_user(self.request(fresh)))["name"], "Renamed")
            await server.update_user("u", server.UserUpdateIn(active=False), {"role": "xras", "id": "test-central-admin"})
            with self.assertRaises(HTTPException):
                await server.get_audio_principal(self.request(fresh))
        asyncio.run(run())

    def test_volume_persists_post_and_patch(self):
        async def run():
            manager = {"role": "manager", "customer_id": "own"}
            doc = await server.create_device(server.DeviceIn(name="Test", volume=0), manager)
            updated = await server.update_device(doc["id"], server.DeviceUpdateIn(volume=100), manager)
            self.assertEqual(updated["volume"], 100)
        asyncio.run(run())

    def test_concurrent_password_changes_increment_session_generation(self):
        async def run():
            await asyncio.gather(*(server.update_user("u", server.UserUpdateIn(password="new-password-" + str(i)),
                                                     {"role": "xras", "id": "test-central-admin"}) for i in range(2)))
            self.assertEqual(self.db.raw.users.find_one({"id": "u"})["token_version"], 2)
        asyncio.run(run())

    def test_session_versions_expiry_and_xras_remain_enforced(self):
        async def run():
            self.db.raw.users.update_one({"id": "u"}, {"$set": {"role": "xras"}})
            token = server.create_access_token("u", self.user["email"])
            self.assertEqual((await server.get_audio_principal(self.request(token)))["role"], "xras")
            for claims in ({"token_version": -1}, {"token_version": "0"}, {"token_version": True}, {"exp": 1}):
                bad = server.jwt.encode({"sub": "u", "type": "access", "exp": 4102444800, **claims},
                                        server.get_jwt_secret(), algorithm=server.JWT_ALGORITHM)
                for authenticate in (server.get_current_user, server.get_audio_principal):
                    with self.assertRaises(HTTPException): await authenticate(self.request(bad))
        asyncio.run(run())

    def test_asgi_volume_and_password_validation_before_writes(self):
        async def request(method, path, body):
            messages = []
            async def receive():
                return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
            async def send(message): messages.append(message)
            await server.app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                              "method": method, "scheme": "http", "path": path, "query_string": b"",
                              "root_path": "", "headers": [(b"content-type", b"application/json")],
                              "client": ("127.0.0.1", 1), "server": ("test", 80)}, receive, send)
            return next(m["status"] for m in messages if m["type"] == "http.response.start")
        async def run():
            server.app.dependency_overrides[server.get_current_user] = lambda: {"role": "xras"}
            try:
                for volume in (-1, 101, -(10**30), 10**30):
                    for method, path in (("POST", "/api/devices"), ("PATCH", "/api/devices/missing")):
                        self.assertEqual(await request(method, path, {"name": "Test", "customer_id": "own", "volume": volume}), 422)
                for password in ("", " " * 8, "short", "ü" * 37):
                    self.assertEqual(await request("POST", "/api/users/managers", {
                        "name": "Test", "email": "test@example.invalid", "customer_id": "own", "password": password}), 422)
                    self.assertEqual(await request("PATCH", "/api/users/u", {"password": password}), 422)
                self.assertEqual(self.db.raw.devices.count_documents({}), 0)
                self.assertEqual(self.db.raw.users.count_documents({}), 1)
            finally: server.app.dependency_overrides.clear()
        asyncio.run(run())

    def test_schedule_create_and_partial_patch_validate_combined_times(self):
        async def run():
            manager = {"role": "manager", "customer_id": "own"}
            for start, end in (("09:00", "09:00"), ("23:00", "01:00")):
                with self.assertRaises(HTTPException):
                    await server.create_schedule(server.ScheduleIn(title="Test", type="playlist", ref_id="p",
                                                                  start_time=start, end_time=end), manager)
            doc = await server.create_schedule(server.ScheduleIn(title="Test", type="playlist", ref_id="p",
                                                                 start_time="08:15", end_time="09:45"), manager)
            with self.assertRaises(HTTPException):
                await server.update_schedule(doc["id"], server.ScheduleUpdateIn(start_time="10:00"), manager)
            self.assertEqual(self.db.raw.schedules.find_one({"id": doc["id"]})["start_time"], "08:15")
            updated = await server.update_schedule(doc["id"], server.ScheduleUpdateIn(end_time=None), manager)
            self.assertIsNone(updated["end_time"])
            self.assertEqual(updated["start_time"], "08:15")
        asyncio.run(run())
