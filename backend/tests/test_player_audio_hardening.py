from tests.audit_support import FakeObjectStream, response_body
import asyncio
from io import BytesIO
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException, UploadFile
from starlette.requests import Request
from tests.audit_support import Database, server, wav_bytes

PUT_OBJECT = server.put_object


class PlayerAudioHardeningTests(unittest.TestCase):
    def setUp(self):
        self.db = Database()
        patcher = patch.object(server, "db", self.db)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.device = {"id": "device", "customer_id": "own", "branch_id": "branch", "name": "Player",
                       "activated": True, "api_key": "key", "current_playlist_id": "playlist"}
        self.db.raw.devices.insert_one(self.device)
        self.db.raw.customers.insert_one({"id": "own", "active": True})
        self.db.raw.branches.insert_one({"id": "branch", "customer_id": "own", "active": True})
        self.db.raw.playlists.insert_one({"id": "playlist", "customer_id": "own", "active": False})
        self.db.raw.announcements.insert_one({"id": "announcement", "customer_id": "own", "storage_path": "xras/audio/own/a.wav",
                                              "target_branch_ids": ["different-branch"], "target_device_ids": []})
        self.db.raw.files.insert_one({"id": "file", "owner_type": "announcement", "owner_id": "announcement", "customer_id": "own",
                                      "storage_path": "xras/audio/own/a.wav", "is_deleted": False})
        self.storage = MagicMock(return_value=(FakeObjectStream(b"audio"), "audio/wav"))
        patcher = patch.object(server, "get_object", self.storage)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_inactive_playlist_not_returned_in_config_or_playlist(self):
        config = asyncio.run(server.player_config(self.device))
        self.assertIsNone(config["playlist"])
        self.assertIsNone(config["current_playlist_id"])
        self.assertEqual(asyncio.run(server.player_playlist(self.device)), {"playlist": None, "tracks": []})
        self.db.raw.playlists.update_one({"id": "playlist"}, {"$set": {"active": True}})
        self.assertEqual(asyncio.run(server.player_config(self.device))["current_playlist_id"], "playlist")

    def test_query_token_rejected_header_and_device_key_preserved(self):
        request = Request({"type": "http", "headers": [], "query_string": b"auth=secret"})
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(server.get_audio_principal(request))
        self.assertEqual(caught.exception.status_code, 401)
        self.db.raw.users.insert_one({"id": "user", "role": "manager", "customer_id": "own", "active": True})
        with patch.object(server, "get_jwt_secret", return_value="secret"), patch.object(server.jwt, "decode", return_value={"sub": "user", "type": "access"}):
            request = Request({"type": "http", "headers": [(b"authorization", b"Bearer token")], "query_string": b"auth=bad"})
            self.assertEqual(asyncio.run(server.get_audio_principal(request))["role"], "manager")
        request = Request({"type": "http", "headers": [(b"x-device-key", b"key")], "query_string": b"auth=bad"})
        principal = asyncio.run(server.get_audio_principal(request))
        self.assertEqual(principal["device_id"], "device")
        self.assertEqual(principal["branch_id"], "branch")

    def test_wrong_branch_denied_branch_device_and_global_targets_allowed(self):
        principal = {"kind": "device", "customer_id": "own", "device_id": "device", "branch_id": "branch"}
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(server.stream_announcement("announcement", principal))
        self.assertEqual(caught.exception.status_code, 404)
        self.storage.assert_not_called()
        for targets in ({"target_branch_ids": ["branch"]},
                        {"target_branch_ids": ["different-branch"], "target_device_ids": ["device"]},
                        {"target_branch_ids": [], "target_device_ids": []}):
            self.db.raw.announcements.update_one({"id": "announcement"}, {"$set": targets})
            self.assertEqual(response_body(asyncio.run(server.stream_announcement("announcement", principal))), b"audio")

    def test_manager_xras_target_access_unaffected(self):
        for role, cid in (("manager", "own"), ("xras", None)):
            self.assertEqual(response_body(asyncio.run(server.stream_announcement(
                "announcement", {"kind": "user", "role": role, "customer_id": cid}))), b"audio")

    def test_retired_final_target_cannot_broadcast_direct_audio(self):
        self.db.raw.announcements.update_one({"id": "announcement"}, {"$set": {
            "target_branch_ids": [], "target_device_ids": [], "active": False}})
        with self.assertRaises(HTTPException):
            asyncio.run(server.stream_announcement("announcement", {"kind": "device", "customer_id": "own"}))
        self.storage.assert_not_called()

    def test_track_remains_customer_wide(self):
        self.db.raw.tracks.insert_one({"id": "track", "customer_id": "own", "storage_path": "xras/audio/own/t.wav"})
        self.db.raw.files.insert_one({"id": "track-file", "owner_type": "track", "owner_id": "track", "customer_id": "own",
                                      "storage_path": "xras/audio/own/t.wav", "is_deleted": False})
        self.assertEqual(response_body(asyncio.run(server.stream_track("track", {"kind": "device", "customer_id": "own"}))), b"audio")


class UploadValidationTests(unittest.TestCase):
    def setUp(self):
        self.db = Database()
        self.db.raw.customers.insert_one({"id": "own"})
        self.storage = MagicMock(side_effect=lambda path, data, mime: {"path": path, "size": len(data)})
        for patcher in (patch.object(server, "db", self.db), patch.object(server, "put_object", self.storage)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def upload(self, name, data, customer="own"):
        return asyncio.run(server.save_audio_upload(UploadFile(filename=name, file=BytesIO(data)), customer, "track", "track"))

    def test_valid_wav_is_saved_under_generated_safe_path(self):
        meta = self.upload("tone.wav", wav_bytes())
        self.assertTrue(meta["storage_path"].startswith("xras/audio/own/"))
        self.assertEqual(self.db.raw.files.count_documents({"is_deleted": False}), 1)

    def test_real_supported_audio_fixtures_all_formats(self):
        for ext in server.ALLOWED_AUDIO_EXT:
            with self.subTest(ext=ext):
                data = (Path(__file__).parent / "fixtures" / ("silence." + ext)).read_bytes()
                meta = self.upload("silence." + ext, data)
                self.assertEqual(meta["content_type"], server.AUDIO_MIME[ext])

    def test_fake_audio_all_extensions_rejected_before_storage_or_db(self):
        for ext in server.ALLOWED_AUDIO_EXT:
            with self.subTest(ext=ext), self.assertRaises(HTTPException):
                self.upload("fake." + ext, b"<script>not audio</script>")
        self.storage.assert_not_called()
        self.assertEqual(self.db.raw.files.count_documents({}), 0)

    def test_wrong_extension_and_header_only_rejected(self):
        for name, data in (("fake.mp3", wav_bytes()), ("fake.wav", b"RIFF\x24\x00\x00\x00WAVE"), ("fake.wav", wav_bytes()[:-100])):
            with self.assertRaises(HTTPException):
                self.upload(name, data)
        self.storage.assert_not_called()

    def test_filename_and_customer_path_traversal_rejected(self):
        for name in ("../tone.wav", "..\\tone.wav", "/tone.wav", "C:\\tone.wav", "a%2ftone.wav", "a\x00.wav"):
            with self.subTest(name=name), self.assertRaises(HTTPException):
                self.upload(name, wav_bytes())
        with self.assertRaises(HTTPException):
            self.upload("tone.wav", wav_bytes(), "../other")
        self.storage.assert_not_called()

    def test_storage_paths_rejected_before_network(self):
        paths = ("../a.wav", "/xras/audio/a.wav", "C:\\a.wav", "xras/audio/../a.wav",
                 "xras/audio/a%2fb.wav", "xras/audio/a\\b.wav", "xras/audio//a.wav", "other/audio/a.wav")
        with patch.object(server, "init_storage") as storage:
            for path in paths:
                for operation in (lambda: PUT_OBJECT(path, b"audio", "audio/wav"), lambda: server.get_object(path)):
                    with self.assertRaises(HTTPException):
                        operation()
            storage.assert_not_called()

    def test_unexpected_storage_response_creates_no_db_record(self):
        self.storage.side_effect = None
        self.storage.return_value = {"path": "xras/audio/other/file.wav", "size": 100}
        with self.assertRaises(HTTPException):
            self.upload("tone.wav", wav_bytes())
        self.assertEqual(self.db.raw.files.count_documents({}), 0)

    def test_track_db_failure_retires_new_file_record(self):
        self.db.raw.customers.insert_one({"id": "own"})
        with patch.object(self.db, "tracks") as tracks:
            from unittest.mock import AsyncMock
            tracks.insert_one = AsyncMock(side_effect=RuntimeError("DB failed"))
            tracks.find_one = AsyncMock(return_value=None)
            with self.assertRaises(RuntimeError):
                asyncio.run(server.upload_track(file=UploadFile(filename="tone.wav", file=BytesIO(wav_bytes())),
                    title="Tone", artist="", duration="", customer_id="own", user={"role": "xras"}))
        self.assertEqual(self.db.raw.files.count_documents({"is_deleted": True}), 1)
