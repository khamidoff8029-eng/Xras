"""ASGI API tests with a synthetic in-memory database and private temp files."""
import unittest
from unittest.mock import patch

import httpx

from tests.audit_support import Database, server, wav_bytes


class LocalMusicApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import tempfile
        self.folder = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(self.folder.cleanup)
        from pathlib import Path
        self.db = Database()
        self.patchers = [patch.object(server, "db", self.db),
                         patch.dict(server.os.environ, {"XRAS_LOCAL_MUSIC_DIR": str(Path(self.folder.name).resolve()),
                                                       "XRAS_STORAGE_BACKEND": "local",
                                                       "JWT_SECRET": "synthetic-local-tests-only-0123456789abcdef"})]
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        server.app.dependency_overrides[server.get_current_user] = lambda: {"id": "manager", "role": "manager", "customer_id": "own"}
        self.addCleanup(server.app.dependency_overrides.clear)
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://isolated.invalid")
        self.addAsyncCleanup(self.http.aclose)
        for cid in ("own", "other"):
            await self.db.customers.insert_one({"id": cid, "active": True})
            await self.db.devices.insert_one({"id": cid + "-device", "customer_id": cid,
                                               "api_key": cid + "-key", "activated": True})

    async def test_upload_download_and_cross_tenant_denial(self):
        audio = wav_bytes()
        response = await self.http.post("/api/tracks/upload", data={"title": "Synthetic"},
                                        files={"file": ("test.wav", audio, "audio/wav")})
        self.assertEqual(response.status_code, 201, response.text)
        track = response.json()
        self.assertTrue(track["storage_path"].startswith("xras/audio/__local_music_v1__/own/"))
        own = await self.http.get("/api/audio/track/" + track["id"], headers={"X-Device-Key": "own-key"})
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own.content, audio)
        other = await self.http.get("/api/audio/track/" + track["id"], headers={"X-Device-Key": "other-key"})
        self.assertEqual(other.status_code, 404)
        await self.db.users.insert_one({"id": "other-manager", "email": "other@example.invalid", "role": "manager", "customer_id": "other", "active": True})
        token = server.create_access_token("other-manager", "other@example.invalid")
        manager = await self.http.get("/api/audio/track/" + track["id"], headers={"Authorization": "Bearer " + token})
        self.assertEqual(manager.status_code, 404)
        anonymous = await self.http.get("/api/audio/track/" + track["id"])
        self.assertEqual(anonymous.status_code, 401)
        await self.db.devices.update_one({"id": "own-device"}, {"$set": {"activated": False}})
        revoked = await self.http.get("/api/audio/track/" + track["id"], headers={"X-Device-Key": "own-key"})
        self.assertEqual(revoked.status_code, 401)

    async def test_announcement_upload_and_device_download_stay_local(self):
        audio = wav_bytes()
        await self.db.announcements.insert_one({"id": "announce", "customer_id": "own", "active": True})
        with patch.object(server.requests, "post", side_effect=AssertionError("network must not be called")):
            response = await self.http.post("/api/announcements/announce/audio", files={"file": ("test.wav", audio, "audio/wav")})
            self.assertEqual(response.status_code, 200, response.text)
            doc = await self.db.announcements.find_one({"id": "announce"})
            self.assertTrue(doc["storage_path"].startswith("xras/audio/__local_music_v1__/own/"))
            result = await self.http.get("/api/audio/announcement/announce", headers={"X-Device-Key": "own-key"})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.content, audio)
            denied = await self.http.get("/api/audio/announcement/announce", headers={"X-Device-Key": "other-key"})
            self.assertEqual(denied.status_code, 404)

    async def test_unknown_legacy_object_does_not_contact_provider(self):
        key = "xras/audio/own/unmatched.wav"
        await self.db.tracks.insert_one({"id": "missing", "customer_id": "own", "storage_path": key})
        await self.db.files.insert_one({"owner_type": "track", "owner_id": "missing", "customer_id": "own", "storage_path": key, "is_deleted": False})
        with patch.object(server.requests, "get", side_effect=AssertionError("network must not be called")), \
             patch.object(server.requests, "post", side_effect=AssertionError("network must not be called")):
            result = await self.http.get("/api/audio/track/missing", headers={"X-Device-Key": "own-key"})
            self.assertEqual(result.status_code, 404)

    async def test_local_initialization_does_not_need_remote_credentials(self):
        with patch.object(server.requests, "post", side_effect=AssertionError("network must not be called")):
            self.assertEqual(server.init_storage(True), "local")

    async def test_local_mode_never_writes_or_deletes_unmapped_remote_objects(self):
        from fastapi import HTTPException
        with patch.object(server.requests, "put", side_effect=AssertionError("network must not be called")), \
             patch.object(server.requests, "delete", side_effect=AssertionError("network must not be called")):
            with self.assertRaises(HTTPException):
                server.put_object("xras/audio/own/unknown.wav", b"sample", "audio/wav")
            with self.assertRaises(ValueError):
                server.delete_object("xras/audio/own/unknown.wav")

    async def test_delete_track_marks_file_retired_and_local_gc_removes_it(self):
        from datetime import datetime, timedelta, timezone
        response = await self.http.post("/api/tracks/upload", files={"file": ("test.wav", wav_bytes(), "audio/wav")})
        self.assertEqual(response.status_code, 201, response.text)
        track = response.json()
        deleted = await self.http.delete("/api/tracks/" + track["id"])
        self.assertEqual(deleted.status_code, 200, deleted.text)
        with patch.object(server.requests, "delete", side_effect=AssertionError("network must not be called")):
            result = await server.run_storage_gc(execute=True, provider_delete_confirmed=True, now=datetime.now(timezone.utc) + timedelta(days=2))
            self.assertEqual(result["deleted"], 1)
        self.assertFalse(server.local_music_storage.location(track["storage_path"])[1].exists())

    async def test_migrated_legacy_key_streams_without_remote_or_database_rewrite(self):
        from contextlib import contextmanager
        from pathlib import Path
        import music_migration
        audio = wav_bytes()
        key = "xras/audio/own/oldtrack.wav"
        @contextmanager
        def source(_):
            yield [audio]
        music_migration.copy_inventory([{"customer_id": "own", "storage_path": key, "size": len(audio)}], Path(self.folder.name).resolve(), source)
        await self.db.tracks.insert_one({"id": "legacy", "customer_id": "own", "storage_path": key})
        await self.db.files.insert_one({"owner_type": "track", "owner_id": "legacy", "customer_id": "own", "storage_path": key, "is_deleted": False})
        with patch.dict(server.os.environ, {"XRAS_LEGACY_MUSIC_MANIFEST": str(Path(self.folder.name).resolve() / "manifest.json")}), \
             patch.object(server, "init_storage", side_effect=AssertionError("remote must not be called")):
            response = await self.http.get("/api/audio/track/legacy", headers={"X-Device-Key": "own-key"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, audio)
            denied = await self.http.get("/api/audio/track/legacy", headers={"X-Device-Key": "other-key"})
            self.assertEqual(denied.status_code, 404)
        self.assertEqual((await self.db.tracks.find_one({"id": "legacy"}))["storage_path"], key)
