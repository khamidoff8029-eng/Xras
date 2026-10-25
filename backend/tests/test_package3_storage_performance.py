"""Fake storage, deterministic loop scheduling, and synthetic capacity sanity."""
import asyncio
from datetime import datetime, timedelta, timezone
from io import BytesIO
import threading
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException, Response, UploadFile
from starlette.requests import Request
import httpx
import requests
from tests.audit_support import Database, server, wav_bytes, FakeObjectStream
from tests.test_package3_relationships import MANAGER, XRAS
import storage_lifecycle


class LoopTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = Database()
        self.database.raw.customers.insert_one({"id": "own", "active": True})
        self.database.raw.devices.insert_one({"id": "device", "customer_id": "own", "activated": True})
        patcher = patch.object(server, "db", self.database)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def while_worker_blocked(self, operation, slow_function, result):
        entered = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()
        def slow(*args, **kwargs):
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(3):
                raise AssertionError("The async probe could not run before worker release")
            return result(*args, **kwargs) if callable(result) else result
        with patch.object(server, slow_function, side_effect=slow):
            task = asyncio.create_task(operation())
            try:
                await asyncio.wait_for(entered.wait(), 2)
                await asyncio.wait_for(asyncio.sleep(0), 1)
                heartbeat = await asyncio.wait_for(server.player_heartbeat(
                    Request({"type": "http", "headers": []}), {"id": "device", "customer_id": "own"}), 1)
                self.assertTrue(heartbeat["ok"])
                self.assertFalse(task.done())
            finally:
                release.set()
            await asyncio.wait_for(task, 3)

    async def test_slow_put_does_not_block_timer_or_heartbeat(self):
        await self.while_worker_blocked(
            lambda: server.save_audio_upload(UploadFile(filename="a.wav", file=BytesIO(wav_bytes())), "own", "track", "track"),
            "put_object", lambda path, data, mime: {"path": path, "size": len(data)})

    async def test_slow_bcrypt_verify_does_not_block_timer_or_heartbeat(self):
        self.database.raw.users.insert_one({"id": "user", "email": "user@example.invalid", "name": "User",
            "role": "manager", "customer_id": "own", "password_hash": "synthetic", "active": True})
        await self.while_worker_blocked(lambda: server.login(server.LoginIn(
            email="user@example.invalid", password="synthetic-password"), Request({"type": "http", "headers": []})), "verify_password", True)

    async def test_slow_bcrypt_hash_does_not_block_timer_or_heartbeat(self):
        self.database.raw.users.insert_one({"id": "user", "role": "manager"})
        await self.while_worker_blocked(lambda: server.update_user("user", server.UserUpdateIn(
            password="synthetic-password"), {**XRAS, "id": "synthetic-admin"}), "hash_password", "synthetic-hash")

    async def test_slow_audio_parser_does_not_block_timer_or_heartbeat(self):
        parser = server.validate_audio_content
        with patch.object(server, "put_object", side_effect=lambda path, data, mime: {"path": path, "size": len(data)}):
            await self.while_worker_blocked(
                lambda: server.save_audio_upload(UploadFile(filename="a.wav", file=BytesIO(wav_bytes())), "own", "track", "track"),
                "validate_audio_content", parser)

    async def test_slow_get_headers_does_not_block_timer_or_heartbeat(self):
        self.database.raw.tracks.insert_one({"id": "track", "customer_id": "own", "storage_path": "xras/audio/own/a.wav"})
        self.database.raw.files.insert_one({"owner_type": "track", "owner_id": "track", "customer_id": "own",
                                           "storage_path": "xras/audio/own/a.wav", "is_deleted": False})
        await self.while_worker_blocked(lambda: server.stream_track("track", {"kind": "device", "customer_id": "own"}),
                                      "get_object", lambda path: (FakeObjectStream(b"audio"), "audio/wav"))


class StreamResponse:
    def __init__(self, status=200, chunks=None):
        self.status_code = status
        self.headers = {"Content-Type": "audio/wav"}
        self.chunks = chunks or [b"a" * 65536, b"b" * 65536, b"c"]
        self.closed = False
        self.chunk_size = None

    @property
    def content(self):
        raise AssertionError("Whole-object buffering is forbidden")

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError("Synthetic HTTP error")

    def iter_content(self, chunk_size):
        self.chunk_size = chunk_size
        yield from self.chunks

    def close(self):
        self.closed = True


class StorageTransportTests(unittest.TestCase):
    def test_real_local_http_put_get_delete_and_404(self):
        objects = {}
        received = []
        class Handler(BaseHTTPRequestHandler):
            def do_PUT(self):
                received.append(("PUT", self.headers.get("X-Storage-Key")))
                data = self.rfile.read(int(self.headers["Content-Length"]))
                objects[self.path] = data
                self.send_response(200)
                self.end_headers()
                path = self.path.split("/objects/", 1)[1]
                self.wfile.write(json.dumps({"path": path, "size": len(data)}).encode())
            def do_GET(self):
                received.append(("GET", self.headers.get("X-Storage-Key")))
                self.send_response(200 if self.path in objects else 404)
                self.send_header("Content-Type", "audio/wav")
                self.end_headers()
                self.wfile.write(objects.get(self.path, b""))
            def do_DELETE(self):
                received.append(("DELETE", self.headers.get("X-Storage-Key")))
                self.send_response(204 if objects.pop(self.path, None) is not None else 404)
                self.end_headers()
            def log_message(self, *args):
                pass
        http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.object(server, "init_storage", return_value="synthetic-local-only"), \
                    patch.object(server, "STORAGE_URL", f"http://127.0.0.1:{http.server_port}"):
                data = wav_bytes()
                result = server.put_object("xras/audio/own/a.wav", data, "audio/wav")
                self.assertEqual(result["size"], len(data))
                stream, mime = server.get_object(result["path"])
                self.assertEqual(b"".join(stream), data)
                self.assertEqual(mime, "audio/wav")
                server.delete_object(result["path"])
                server.delete_object(result["path"])
            self.assertEqual([method for method, _ in received], ["PUT", "GET", "DELETE", "DELETE"])
            self.assertTrue(all(key == "synthetic-local-only" for _, key in received))
        finally:
            http.shutdown()
            http.server_close()
            thread.join()

    def test_get_streams_bounded_chunks_and_closes(self):
        response = StreamResponse()
        with patch.object(server, "init_storage", return_value="synthetic"), patch.object(server.requests, "get", return_value=response) as get:
            stream, mime = server.get_object("xras/audio/own/a.wav")
            self.assertEqual(mime, "audio/wav")
            self.assertFalse(response.closed)
            self.assertEqual([len(chunk) for chunk in stream], [65536, 65536, 1])
            self.assertEqual(response.chunk_size, 65536)
            self.assertTrue(response.closed)
            self.assertTrue(get.call_args.kwargs["stream"])
            self.assertFalse(get.call_args.kwargs["allow_redirects"])

    def test_stream_error_and_operation_budget_close_resource(self):
        response = StreamResponse()
        stream = server.ObjectStream(response)
        stream.deadline = 0
        with self.assertRaises(requests.Timeout):
            list(stream)
        self.assertTrue(response.closed)

    def test_get_redirect_closes_without_following(self):
        response = StreamResponse(status=302)
        with patch.object(server, "init_storage", return_value="synthetic"), patch.object(server.requests, "get", return_value=response) as get:
            with self.assertRaises(HTTPException):
                server.get_object("xras/audio/own/a.wav")
            get.assert_called_once()
            self.assertTrue(response.closed)

    def test_delete_normal_404_redirect_timeout_and_idempotency(self):
        for status in (204, 404, 302, 307, 500):
            response = StreamResponse(status=status)
            with self.subTest(status=status), patch.object(server, "init_storage", return_value="synthetic"), \
                    patch.object(server.requests, "delete", return_value=response) as delete:
                if status in (204, 404):
                    server.delete_object("xras/audio/own/a.wav")
                    server.delete_object("xras/audio/own/a.wav")
                else:
                    with self.assertRaises((HTTPException, requests.HTTPError)):
                        server.delete_object("xras/audio/own/a.wav")
                self.assertTrue(response.closed)
                self.assertFalse(delete.call_args.kwargs["allow_redirects"])
                self.assertEqual(delete.call_args.kwargs["timeout"], (5, 60))
        with patch.object(server, "init_storage", return_value="synthetic"), \
                patch.object(server.requests, "delete", side_effect=requests.Timeout()) as delete:
            with self.assertRaises(requests.Timeout):
                server.delete_object("xras/audio/own/a.wav")
            delete.assert_called_once()


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = Database()
        self.database.raw.customers.insert_one({"id": "own"})
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.path = "xras/audio/own/a.wav"
        patcher = patch.object(server, "db", self.database)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.delete = Mock()
        patcher = patch.object(server, "delete_object", self.delete)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def candidate(self, grace=86400):
        await storage_lifecycle.register_candidate(server.__dict__, self.path, "own", now=self.now, grace_seconds=grace)

    async def test_grace_dry_run_and_explicit_provider_gate(self):
        await self.candidate()
        early = await server.run_storage_gc(now=self.now + timedelta(hours=23))
        self.assertEqual(early["eligible"], 0)
        later = await server.run_storage_gc(now=self.now + timedelta(hours=25))
        self.assertEqual(later["eligible"], 1)
        self.assertTrue(later["dry_run"])
        self.delete.assert_not_called()
        with self.assertRaises(HTTPException):
            await server.run_storage_gc(execute=True, now=self.now + timedelta(days=2))
        self.delete.assert_not_called()

    async def test_live_tracks_announcements_and_files_protected(self):
        await self.candidate(grace=0)
        for name in ("tracks", "announcements", "files"):
            with self.subTest(collection=name):
                self.database.raw[name].insert_one({"id": "live", "storage_path": self.path, "is_deleted": False})
                result = await server.run_storage_gc(execute=True, provider_delete_confirmed=True, now=self.now)
                self.assertEqual(result["protected"], 1)
                self.delete.assert_not_called()
                self.database.raw[name].delete_many({})

    async def test_delete_retry_and_repeated_runs_are_idempotent(self):
        await self.candidate(grace=0)
        self.delete.side_effect = requests.Timeout()
        result = await server.run_storage_gc(execute=True, provider_delete_confirmed=True, now=self.now)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(self.database.raw.storage_gc.find_one({})["state"], "deleting")
        with self.assertRaises(HTTPException):
            await server.insert_customer_document("tracks", {"id": "late", "customer_id": "own", "storage_path": self.path})
        self.delete.side_effect = None
        result = await server.run_storage_gc(execute=True, provider_delete_confirmed=True, now=self.now)
        self.assertEqual(result["deleted"], 1)
        await server.run_storage_gc(execute=True, provider_delete_confirmed=True, now=self.now)
        self.assertEqual(self.delete.call_count, 2)

    async def test_legacy_retired_file_gets_fresh_grace_not_immediate_delete(self):
        self.database.raw.files.insert_one({"id": "old", "customer_id": "own", "storage_path": self.path,
                                           "is_deleted": True, "created_at": "2000-01-01"})
        result = await server.run_storage_gc(execute=True, provider_delete_confirmed=True, now=self.now)
        self.assertEqual(result["deleted"], 0)
        self.delete.assert_not_called()
        result = await server.run_storage_gc(execute=True, provider_delete_confirmed=True, now=self.now + timedelta(days=2))
        self.assertEqual(result["deleted"], 1)

    async def test_put_and_file_insert_failure_leave_delayed_candidate(self):
        for operation in ("put", "insert"):
            self.database.raw.storage_gc.delete_many({})
            self.database.fail_operation = ("files", "insert_one") if operation == "insert" else None
            with patch.object(server, "put_object", side_effect=RuntimeError("synthetic") if operation == "put" else
                              lambda path, data, mime: {"path": path, "size": len(data)}):
                with self.assertRaises(RuntimeError):
                    await server.save_audio_upload(UploadFile(filename="a.wav", file=BytesIO(wav_bytes())), "own", "track", "track")
            candidate = self.database.raw.storage_gc.find_one({})
            self.assertIsNotNone(candidate)
            self.assertEqual(candidate["state"], "pending")
            self.assertGreater(candidate["not_before"], candidate["discovered_at"])

    async def test_usage_deduplicates_paths_and_is_tenant_scoped_without_arbitrary_quota(self):
        self.database.raw.files.insert_many([
            {"customer_id": "own", "storage_path": self.path, "size": 10, "is_deleted": False},
            {"customer_id": "own", "storage_path": self.path, "size": 10, "is_deleted": False},
            {"customer_id": "other", "storage_path": "xras/audio/other/a.wav", "size": 999, "is_deleted": False}])
        result = await server.storage_usage(customer_id="other", user=MANAGER)
        self.assertEqual(result["active_bytes"], 10)
        self.assertEqual(result["active_objects"], 1)
        self.assertIsNone(result["quota_bytes"])

    async def test_protected_objects_do_not_starve_later_batches(self):
        await self.candidate(grace=0)
        self.database.raw.tracks.insert_one({"id": "track", "storage_path": self.path})
        await storage_lifecycle.register_candidate(server.__dict__, "xras/audio/own/b.wav", "own",
                                                  now=self.now + timedelta(seconds=1), grace_seconds=0)
        result = await server.run_storage_gc(now=self.now + timedelta(seconds=2), batch_size=1)
        self.assertEqual(result["protected"], 1)
        result = await server.run_storage_gc(now=self.now + timedelta(seconds=3), batch_size=1)
        self.assertEqual(result["eligible"], 1)


class QueryIndexTests(unittest.IsolatedAsyncioTestCase):
    async def test_idempotent_non_unique_and_equivalent_legacy_index_reuse(self):
        database = Database()
        collection = database.tracks
        keys = [("customer_id", 1), ("id", 1)]
        await collection.create_index(keys, name="legacy_query")
        await server.ensure_query_index(collection, keys, "tenant_id_page")
        await server.ensure_query_index(collection, keys, "tenant_id_page")
        self.assertEqual(set(database.raw.tracks.index_information()), {"_id_", "legacy_query"})
        self.assertFalse(database.raw.tracks.index_information()["legacy_query"].get("unique", False))

    async def test_name_conflict_does_not_replace_legacy_unique_index(self):
        database = Database()
        await database.devices.create_index("branch_id", name="tenant_id_page", unique=True,
                                           partialFilterExpression={"branch_id": {"$type": "string"}})
        before = database.raw.devices.index_information()
        await server.ensure_query_index(database.devices, [("customer_id", 1), ("id", 1)], "tenant_id_page")
        self.assertEqual(database.raw.devices.index_information(), before)


class StreamingLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_abandoned_stream_closes_upstream_without_buffering(self):
        database = Database()
        path = "xras/audio/own/a.wav"
        database.raw.tracks.insert_one({"id": "track", "customer_id": "own", "storage_path": path})
        database.raw.files.insert_one({"owner_type": "track", "owner_id": "track", "customer_id": "own",
                                      "storage_path": path, "is_deleted": False})
        stream = FakeObjectStream(b"a" * 200000)
        with patch.object(server, "db", database), patch.object(server, "get_object", return_value=(stream, "audio/wav")):
            response = await server.stream_track("track", {"kind": "device", "customer_id": "own"})
            self.assertEqual(len(await response.body_iterator.__anext__()), 65536)
            await response.body_iterator.aclose()
            self.assertTrue(stream.closed)


class CapacityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = Database()
        self.database.raw.customers.insert_many([{"id": f"c{i:03d}", "name": "Synthetic", "active": True} for i in range(100)])
        for name in ("branches", "devices"):
            self.database.raw[name].insert_many([{"id": f"{name}{i:04d}", "customer_id": f"c{i % 100:03d}",
                "branch_id": f"branches{i:04d}", "name": "Synthetic", "status": "offline"} for i in range(1000)])
        self.database.raw.tracks.insert_many([{"id": f"t{i:05d}", "customer_id": f"c{i % 100:03d}"} for i in range(2500)])
        self.database.raw.schedules.insert_many([{"id": f"s{i:05d}", "customer_id": f"c{i % 100:03d}"} for i in range(3000)])
        patcher = patch.object(server, "db", self.database)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_customers_branches_and_devices_have_constant_query_count(self):
        for function, expected, maximum in ((server.list_customers, 100, 4),
                                           (server.list_branches, 1000, 3), (server.list_devices, 1000, 5)):
            self.database.operations.clear()
            result = await function(user=XRAS)
            self.assertEqual(len(result), expected)
            self.assertLessEqual(len(self.database.operations), maximum)
        self.assertNotIn("api_key", result[0])

    async def test_legacy_arrays_no_longer_silently_truncate_and_pages_cover_all_records(self):
        self.assertEqual(len(await server.list_tracks(user=XRAS)), 2500)
        self.assertEqual(len(await server.list_schedules(user=XRAS)), 3000)
        ids = []
        for offset in range(0, 2500, 500):
            response = Response()
            page = await server.list_tracks(user=XRAS, limit=500, offset=offset, response=response)
            ids.extend(doc["id"] for doc in page)
            self.assertEqual(response.headers["X-Total-Count"], "2500")
            self.assertEqual(response.headers["X-Has-More"], "false" if offset == 2000 else "true")
        self.assertEqual(len(set(ids)), 2500)

    async def test_pagination_counts_and_rows_do_not_leak_other_tenant(self):
        manager = {"role": "manager", "customer_id": "c000"}
        response = Response()
        page = await server.list_schedules(customer_id="c099", user=manager, limit=10, response=response)
        self.assertEqual(len(page), 10)
        self.assertEqual(response.headers["X-Total-Count"], "30")
        self.assertTrue(all(doc["customer_id"] == "c000" for doc in page))
        self.assertEqual(response.headers["X-Next-Offset"], "10")

    async def test_http_pagination_validation_array_contract_and_cors_headers(self):
        server.app.dependency_overrides[server.get_current_user] = lambda: {"role": "manager", "customer_id": "c000"}
        self.addCleanup(server.app.dependency_overrides.clear)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://isolated.invalid") as client:
            for query in ("limit=0", "limit=501", "offset=-1"):
                self.assertEqual((await client.get("/api/tracks?" + query)).status_code, 422)
            result = await client.get("/api/tracks?limit=10&customer_id=c099", headers={"Origin": "http://localhost:3000"})
            self.assertIsInstance(result.json(), list)
            self.assertEqual(result.headers["X-Total-Count"], "25")
            self.assertIn("X-Total-Count", result.headers["Access-Control-Expose-Headers"])

    async def test_player_announcement_schedule_queries_are_batched_and_uncapped(self):
        self.database.raw.announcements.insert_many([{"id": f"a{i:04d}", "customer_id": "c000", "active": True,
                "target_branch_ids": [], "target_device_ids": []} for i in range(600)])
        self.database.raw.schedules.insert_many([{"id": f"ann{i:03d}", "customer_id": "c000", "type": "announcement",
                "ref_id": "a0000", "active": True, "start_time": "08:00", "target_branch_ids": [], "target_device_ids": []}
                for i in range(55)])
        self.database.operations.clear()
        result = await server.player_announcements({"id": "device", "customer_id": "c000"})
        self.assertEqual(len(result["announcements"]), 600)
        self.assertEqual(len(result["announcements"][0]["schedules"]), 55)
        self.assertEqual(len(self.database.operations), 2)
