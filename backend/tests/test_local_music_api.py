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
