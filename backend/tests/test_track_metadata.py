from io import BytesIO
from pathlib import Path
import unittest
from unittest.mock import patch
import httpx
from mutagen.id3 import ID3, TIT2, TPE1, TALB
from tests.audit_support import Database, server
from track_metadata import metadata, mp3_info, MAX_TAG_BYTES


def tagged_mp3(title="İstanbul Gecesi", artist="Sanatçı", album="Albüm"):
    tags = ID3()
    for key, cls, value in (("TIT2", TIT2, title), ("TPE1", TPE1, artist), ("TALB", TALB, album)):
        tags.add(cls(encoding=3, text=[value]))
    target = BytesIO()
    tags.save(target, v2_version=3)
    return target.getvalue() + (Path(__file__).parent / "fixtures/silence.mp3").read_bytes()


class MetadataTests(unittest.IsolatedAsyncioTestCase):
    async def make_database(self): return Database()

    async def asyncSetUp(self):
        self.db = await self.make_database()
        db_patch = patch.object(server, "db", self.db)
        db_patch.start(); self.addCleanup(db_patch.stop)
        self.user = {"id": "staff", "role": "manager", "customer_id": "own"}
        server.app.dependency_overrides[server.get_current_user] = lambda: self.user
        self.addCleanup(server.app.dependency_overrides.clear)
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://isolated.invalid")
        self.addAsyncCleanup(self.http.aclose)
        await self.db.customers.insert_one({"id": "own", "active": True})
        await self.db.customers.insert_one({"id": "other", "active": True})
        storage = patch.object(server, "put_object", side_effect=lambda path, data, mime: {"path": path, "size": len(data)})
        self.storage = storage.start(); self.addCleanup(storage.stop)

    async def upload(self, data=None, name="artist_track.mp3", **fields):
        return await self.http.post("/api/tracks/upload", data=fields, files={"file": (name, tagged_mp3() if data is None else data, "audio/mpeg")})

    async def test_id3_preview_no_database_or_storage_write_and_manual_overrides(self):
        body = tagged_mp3()
        response = await self.http.post("/api/tracks/metadata", files={"file": ("track.mp3", body, "audio/mpeg")})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual((response.json()["title"], response.json()["artist"], response.json()["album"]), ("İstanbul Gecesi", "Sanatçı", "Albüm"))
        self.storage.assert_not_called()
        self.assertEqual(await self.db.tracks.count_documents({}), 0)
        response = await self.upload(body, title="Elle başlık", artist="Elle sanatçı", album="Elle albüm", customer_id="other")
        self.assertEqual(response.status_code, 201, response.text)
        doc = response.json()
        self.assertEqual((doc["title"], doc["artist"], doc["album"], doc["customer_id"]), ("Elle başlık", "Elle sanatçı", "Elle albüm", "own"))
        self.assertGreater(doc["duration_seconds"], 0)
        self.assertEqual(self.storage.call_args.args[1], body)

    async def test_missing_damaged_oversized_tags_and_filename_fallback(self):
        raw = (Path(__file__).parent / "fixtures/silence.mp3").read_bytes()
        for content in (raw, b"ID3\x04\x00\x00\x7f\x7f\x7f\x7f" + raw,
                        tagged_mp3(title="A" * 5000), tagged_mp3(title="<script>alert(1)</script>")):
            result = await self.upload(content, name="My_Long_Set.mp3")
            self.assertEqual(result.status_code, 201, result.text)
            self.assertLessEqual(len(result.json()["title"]), 120)
        huge = tagged_mp3(title="A" * (MAX_TAG_BYTES + 100))
        self.assertEqual((await self.upload(huge)).status_code, 201)
        fallback = metadata(raw, "My_Long_Set.mp3", "mp3", mp3_info(raw))
        # The fixture may have encoder tags but no title.
        self.assertEqual(fallback["title"], "My Long Set")

    async def test_invalid_audio_filename_size_and_user_metadata_rejected_before_storage(self):
        for content, name, fields in ((b"invalid", "bad.mp3", {}), (b"x", "../escape.mp3", {}),
                                     (b"x", "bad.exe", {}), (b"x" * (server.MAX_AUDIO_BYTES + 1), "large.mp3", {}),
                                     (tagged_mp3(), "ok.mp3", {"title": "x" * 121}),
                                     (tagged_mp3(), "ok.mp3", {"artist": "line\nbreak"})):
            result = await self.upload(content, name=name, **fields)
            self.assertIn(result.status_code, (400, 413, 422), result.text)
        self.storage.assert_not_called()

    async def test_edit_preserves_file_id_playlists_schedules_and_updates_device_names(self):
        created = (await self.upload()).json()
        tid = created["id"]
        await self.db.playlists.insert_one({"id": "pl", "customer_id": "own", "track_ids": [tid]})
        await self.db.schedules.insert_one({"id": "schedule", "customer_id": "own", "ref_id": "pl"})
        await self.db.devices.insert_one({"id": "device", "customer_id": "own", "current_playlist_id": "pl", "current_track_id": tid, "next_track_id": tid})
        self.storage.reset_mock()
        result = await self.http.patch("/api/tracks/" + tid, json={"title": "Yeni ad", "artist": "Yeni sanatçı", "album": "Yeni albüm"})
        self.assertEqual(result.status_code, 200, result.text)
        for field in ("id", "storage_path", "size", "duration", "duration_seconds", "original_filename"):
            self.assertEqual(result.json()[field], created[field])
        self.assertEqual((await self.db.playlists.find_one({"id": "pl"}))["track_ids"], [tid])
        self.assertEqual((await self.db.schedules.find_one({"id": "schedule"}))["ref_id"], "pl")
        device = await self.db.devices.find_one({"id": "device"})
        self.assertEqual((device["current_track_title"], device["current_track_artist"], device["next_track_title"]), ("Yeni ad", "Yeni sanatçı", "Yeni ad"))
        self.storage.assert_not_called()

    async def test_tenant_role_field_and_length_security(self):
        own = (await self.upload()).json()["id"]
        await self.db.tracks.insert_one({"id": "foreign", "customer_id": "other", "title": "Foreign"})
        for fields in ({"customer_id": "other"}, {"storage_path": "escape"}, {"title": " "}, {"title": None}, {"album": "a" * 121}, {}):
            self.assertEqual((await self.http.patch("/api/tracks/" + own, json=fields)).status_code, 422)
        self.assertIn((await self.http.patch("/api/tracks/foreign", json={"title": "Denied"})).status_code, (403, 404))
        self.user = {"id": "admin", "role": "xras"}
        self.assertEqual((await self.http.patch("/api/tracks/foreign", json={"title": "Allowed"})).status_code, 200)
        self.user = {"id": "viewer", "role": "viewer"}
        self.assertEqual((await self.http.post("/api/tracks/metadata", files={"file": ("x.mp3", tagged_mp3(), "audio/mpeg")})).status_code, 403)

    async def test_three_hour_duration_stays_one_record_without_splitting(self):
        from types import SimpleNamespace
        with patch.object(server, "validate_audio_content", return_value=SimpleNamespace(length=10800.0)):
            result = await self.upload()
        self.assertEqual(result.status_code, 201)
        self.assertEqual((result.json()["duration"], result.json()["duration_seconds"]), ("3:00:00", 10800.0))
        self.assertEqual(await self.db.tracks.count_documents({}), 1)

    async def test_old_player_names_cannot_revert_edits_or_leak_another_tenant(self):
        tid = (await self.upload()).json()["id"]
        await self.db.devices.insert_one({"id": "device", "customer_id": "own", "activated": True, "api_key": "synthetic-key"})
        await self.db.tracks.insert_one({"id": "foreign", "customer_id": "other", "title": "Secret title"})
        await self.http.patch("/api/tracks/" + tid, json={"title": "Edited", "artist": "Edited artist"})
        response = await self.http.post("/api/player/heartbeat", headers={"X-Device-Key": "synthetic-key"}, json={
            "current_track_id": tid, "current_track_title": "Old title", "current_track_artist": "Old artist", "next_track_id": "foreign"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("Secret title", response.text)
        device = await self.db.devices.find_one({"id": "device"})
        self.assertEqual((device["current_track_title"], device["current_track_artist"]), ("Edited", "Edited artist"))
