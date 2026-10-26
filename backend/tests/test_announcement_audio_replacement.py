from tests.audit_support import Database, FakeObjectStream, response_body
"""Announcement replacement failures must leave the previous audio playable."""
import asyncio
import copy
import importlib.util
from io import BytesIO
import wave
import os
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException, UploadFile

with patch.dict(os.environ, {"MONGO_URL": "mongodb://localhost:27017", "DB_NAME": "announcement_replacement_test"}):
    spec = importlib.util.spec_from_file_location(
        "announcement_replacement_server", Path(__file__).resolve().parents[1] / "server.py"
    )
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)


class AnnouncementReplacementTests(unittest.TestCase):
    def setUp(self):
        self.doc = {"id": "announcement", "customer_id": "own", "storage_path": "old.mp3",
                    "has_file": True, "content_type": "audio/mpeg"}
        self.old = copy.deepcopy(self.doc)
        self.files = [{"id": "old-file", "owner_type": "announcement", "owner_id": "announcement",
                       "storage_path": "old.mp3", "is_deleted": False}]
        self.db = MagicMock()
        self.db.audit_events = Database().audit_events
        self.db.customers.find_one = AsyncMock(return_value={"id": "own"})
        self.db.announcements.find_one = AsyncMock(side_effect=lambda *a: copy.deepcopy(self.doc))
        self.db.__getitem__.return_value = self.db.announcements
        self.db.files.find.return_value.to_list = AsyncMock(side_effect=lambda *a: copy.deepcopy(self.files))
        self.db.files.find_one = AsyncMock(side_effect=lambda *a: next(
            (f for f in self.files if not f["is_deleted"]), None))
        async def insert(doc):
            self.files.append(copy.deepcopy(doc))
        async def update(query, change):
            self.doc.update(change["$set"])
            return MagicMock(matched_count=1)
        async def retire(query, change):
            for f in self.files:
                if ("id" in query and f["id"] in query["id"]["$in"]) or (
                    "storage_path" in query and f["storage_path"] == query["storage_path"]):
                    f.update(change["$set"])
        self.db.files.insert_one = AsyncMock(side_effect=insert)
        self.db.storage_gc.update_one = AsyncMock()
        self.db.storage_gc.find_one = AsyncMock(return_value=None)
        self.db.files.update_one = AsyncMock()
        self.db.files.update_many = AsyncMock(side_effect=retire)
        self.db.announcements.update_one = AsyncMock(side_effect=update)
        self.put = MagicMock(side_effect=lambda path, data, mime: {"path": path, "size": len(data)})
        for patcher in (patch.object(server, "db", self.db), patch.object(server, "put_object", self.put),
                        patch.object(server, "customer_transactions_supported", new=AsyncMock(return_value=False)),
                        patch.object(server, "get_object", side_effect=lambda path: (FakeObjectStream(path.encode()), "audio/mpeg"))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def upload(self, filename="new.wav", data=None):
        if data is None:
            output = BytesIO()
            with wave.open(output, "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(8000)
                audio.writeframes(b"\x00\x00" * 800)
            data = output.getvalue()
        return asyncio.run(server.upload_announcement_audio(
            "announcement", UploadFile(filename=filename, file=BytesIO(data)),
            {"role": "manager", "customer_id": "own"}))

    def assert_old_playable(self):
        self.assertEqual(self.doc, self.old)
        self.assertFalse(self.files[0]["is_deleted"])
        response = asyncio.run(server.stream_announcement(
            "announcement", {"kind": "device", "customer_id": "own"}))
        self.assertEqual(response_body(response), b"old.mp3")

    def test_cleanup_failure_does_not_log_exception_secrets(self):
        self.db.files.insert_one.side_effect = RuntimeError("original-write-failure")
        self.db.files.update_one.side_effect = RuntimeError("synthetic-private-credential")
        with self.assertLogs(server.__name__, level="ERROR") as captured:
            with self.assertRaisesRegex(RuntimeError, "original-write-failure"):
                self.upload()
        self.assertNotIn("synthetic-private-credential", "\n".join(captured.output))
        self.assertTrue(all(record.exc_info is None for record in captured.records))
        self.assert_old_playable()

    def test_storage_failure_preserves_old_audio(self):
        self.put.side_effect = RuntimeError("storage failed")
        with self.assertRaises(RuntimeError):
            self.upload()
        self.assert_old_playable()
        self.db.files.update_many.assert_not_awaited()

    def test_invalid_or_empty_upload_preserves_old_audio(self):
        for filename, data in (("new.txt", b"new"), ("new.mp3", b"")):
            with self.assertRaises(HTTPException):
                self.upload(filename, data)
            self.assert_old_playable()

    def test_file_insert_failure_preserves_old_audio(self):
        self.db.files.insert_one.side_effect = RuntimeError("insert failed")
        with self.assertRaises(RuntimeError):
            self.upload()
        self.assert_old_playable()
        self.db.announcements.update_one.assert_not_awaited()

    def test_success_switches_reference_then_retires_old(self):
        async def update(query, change):
            self.assertFalse(self.files[0]["is_deleted"])
            self.assertEqual(query, {"id": "announcement", "storage_path": "old.mp3"})
            self.doc.update(change["$set"])
            return MagicMock(matched_count=1)
        self.db.announcements.update_one.side_effect = update
        result = self.upload()
        self.assertEqual(result["storage_path"], self.files[1]["storage_path"])
        self.assertTrue(self.files[0]["is_deleted"])
        self.assertFalse(self.files[1]["is_deleted"])
        response = asyncio.run(server.stream_announcement(
            "announcement", {"kind": "device", "customer_id": "own"}))
        self.assertEqual(response_body(response), self.files[1]["storage_path"].encode())

    def test_committed_timeout_is_verified_in_audit_without_retry(self):
        self.test_timeout_after_committed_write_keeps_new_file_live()
        audit = asyncio.run(self.db.audit_events.find_one({}))
        self.assertEqual(audit["outcome"], "success")
        self.assertEqual(self.db.announcements.update_one.await_count, 1)

    def test_unknown_write_result_is_uncertain_and_not_retried(self):
        self.db.announcements.update_one.side_effect = RuntimeError("ambiguous write")
        with self.assertRaises(RuntimeError):
            self.upload()
        audit = asyncio.run(self.db.audit_events.find_one({}))
        self.assertEqual(audit["outcome"], "uncertain")
        self.assertEqual(self.db.announcements.update_one.await_count, 1)

    def test_db_update_failure_preserves_old_and_retires_new_record(self):
        self.db.announcements.update_one.side_effect = RuntimeError("db failed")
        with self.assertRaises(RuntimeError):
            self.upload()
        self.assert_old_playable()
        self.assertTrue(self.files[1]["is_deleted"])

    def test_conflicting_update_does_not_retire_old(self):
        self.db.announcements.update_one.side_effect = None
        self.db.announcements.update_one.return_value = MagicMock(matched_count=0)
        with self.assertRaises(HTTPException) as caught:
            self.upload()
        self.assertEqual(caught.exception.status_code, 409)
        self.assert_old_playable()
        self.assertTrue(self.files[1]["is_deleted"])

    def test_timeout_after_committed_write_keeps_new_file_live(self):
        async def update(query, change):
            self.doc.update(change["$set"])
            raise RuntimeError("response timeout after commit")
        self.db.announcements.update_one.side_effect = update
        with self.assertRaises(RuntimeError):
            self.upload()
        self.assertFalse(self.files[1]["is_deleted"])
        response = asyncio.run(server.stream_announcement(
            "announcement", {"kind": "device", "customer_id": "own"}))
        self.assertEqual(response_body(response), self.files[1]["storage_path"].encode())


if __name__ == "__main__":
    unittest.main()
