"""Package 2 uses mock DB/storage and loopback HTTP only; never loads credentials."""
import asyncio
from io import BytesIO
import json
import threading
import unittest
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
import requests
from fastapi import HTTPException
from production import validate_config, MAX_UPLOAD_BODY
from tests.audit_support import server, Database, wav_bytes


VALID = {"XRAS_ENV": "production", "MONGO_URL": "mongodb://127.0.0.1:27017",
         "DB_NAME": "isolated_test", "JWT_SECRET": "synthetic-only-signing-key-at-least-32-bytes",
         "CORS_ORIGINS": "https://frontend.example.invalid", "EMERGENT_LLM_KEY": "synthetic-only"}


class ConfigTests(unittest.TestCase):
    def test_valid_production_and_development(self):
        self.assertTrue(validate_config(VALID)["production"])
        dev = validate_config({"MONGO_URL": VALID["MONGO_URL"], "DB_NAME": "local"})
        self.assertFalse(dev["production"])
        self.assertIn("http://localhost:3000", dev["cors"])

    def test_invalid_critical_config(self):
        for key, values in {"JWT_SECRET": ("", "short", "x" * 64, "changeme" * 8),
                            "MONGO_URL": ("", "http://localhost"), "DB_NAME": ("", "invalid.name"),
                            "CORS_ORIGINS": ("", "*", "https://good.invalid,*", "https://*.remote.invalid", "http://remote.invalid"),
                            "INTEGRATION_PROXY_URL": ("http://remote.invalid", "https://bad.invalid/path"),
                            "EMERGENT_LLM_KEY": ("",)}.items():
            for value in values:
                with self.subTest(key=key), self.assertRaises(RuntimeError):
                    validate_config({**VALID, key: value})

    def test_render_detects_production(self):
        with self.assertRaises(RuntimeError):
            validate_config({"RENDER": "true", "MONGO_URL": VALID["MONGO_URL"], "DB_NAME": "test"})

    def test_config_errors_do_not_echo_values(self):
        marker = "private-example-not-an-origin"
        with self.assertRaises(RuntimeError) as error:
            validate_config({**VALID, "CORS_ORIGINS": marker})
        self.assertNotIn(marker, str(error.exception))


class ReadinessTests(unittest.IsolatedAsyncioTestCase):
    async def test_ready_unavailable_and_liveness(self):
        for database_ok, storage_ok in ((True, True), (False, True), (True, False)):
            ping = AsyncMock(return_value={"ok": 1}, side_effect=None if database_ok else RuntimeError("synthetic"))
            with patch.dict(server.os.environ, VALID, clear=True), \
                    patch.object(server, "customer_transactions_supported", AsyncMock(return_value=True)), \
                    patch.object(server, "client", SimpleNamespace(admin=SimpleNamespace(command=ping))), \
                    patch.object(server, "init_storage", side_effect=None if storage_ok else requests.Timeout()), \
                    patch.object(server, "storage_key", "synthetic-only" if storage_ok else None), \
                    patch.object(server, "_readiness_checked", 0):
                response = await server.readiness()
                self.assertEqual(response.status_code, 200 if database_ok and storage_ok else 503)
                self.assertEqual(json.loads(response.body)["checks"]["database"], database_ok)
                self.assertEqual(await server.liveness(), {"status": "alive"})

    async def test_storage_probe_is_cached_and_recovers(self):
        with patch.dict(server.os.environ, VALID, clear=True), \
                patch.object(server, "customer_transactions_supported", AsyncMock(return_value=True)), \
                patch.object(server, "client", SimpleNamespace(admin=SimpleNamespace(command=AsyncMock()))), \
                patch.object(server, "init_storage", return_value="synthetic-only") as init, \
                patch.object(server, "storage_key", "synthetic-only"), patch.object(server, "_readiness_checked", 0):
            self.assertEqual((await server.readiness()).status_code, 200)
            self.assertEqual((await server.readiness()).status_code, 200)
            self.assertEqual(init.call_count, 1)

    async def test_startup_fails_before_seed_on_invalid_config_or_db(self):
        for env, ping in (({**VALID, "JWT_SECRET": ""}, AsyncMock()),
                          (VALID, AsyncMock(side_effect=RuntimeError("offline")))):
            with patch.dict(server.os.environ, env, clear=True), \
                    patch.object(server, "client", SimpleNamespace(admin=SimpleNamespace(command=ping))), \
                    patch.object(server, "seed", new_callable=AsyncMock) as seed:
                with self.assertRaises(RuntimeError): await server.startup()
                seed.assert_not_awaited()


class UploadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        db = Database()
        db.raw.customers.insert_one({"id": "own", "active": True})
        self.patchers = [patch.object(server, "db", db), patch.object(server, "put_object",
                          side_effect=lambda path, data, mime: {"path": path, "size": len(data)})]
        for item in self.patchers: item.start()
        server.app.dependency_overrides[server.get_current_user] = lambda: {"id": "u", "role": "manager", "customer_id": "own"}
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://isolated.invalid")

    async def asyncTearDown(self):
        await self.client.aclose()
        server.app.dependency_overrides.clear()
        for item in reversed(self.patchers): item.stop()

    async def test_small_and_maximum_audio_upload(self):
        output = BytesIO()
        with wave.open(output, "wb") as audio:
            audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000)
            audio.writeframes(b"\0" * (server.MAX_AUDIO_BYTES - 44))
        for data in (wav_bytes(), output.getvalue()):
            response = await self.client.post("/api/tracks/upload", files={"file": ("test.wav", data, "audio/wav")})
            self.assertEqual(response.status_code, 201, response.text)

    async def test_file_limit_preserved(self):
        response = await self.client.post("/api/tracks/upload", files={"file": ("test.wav", b"x" * (server.MAX_AUDIO_BYTES + 1))})
        self.assertEqual(response.status_code, 400)
        server.put_object.assert_not_called()

    async def test_request_limit_before_parse(self):
        for length, status in ((501 * 1024 * 1024 + 1, 413), (-1, 400)):
            response = await self.client.post("/api/tracks/upload", content=b"unused",
                        headers={"Content-Type": "multipart/form-data; boundary=test", "Content-Length": str(length)})
            self.assertEqual(response.status_code, status)
        server.put_object.assert_not_called()

    async def test_stream_limit_closes_spooled_file(self):
        from starlette.formparsers import SpooledTemporaryFile
        files = []
        def track(*args, **kwargs):
            value = SpooledTemporaryFile(*args, **kwargs); files.append(value); return value
        async def chunks():
            yield b'--test\r\nContent-Disposition: form-data; name="file"; filename="test.wav"\r\n\r\n'
            for _ in range(502):
                yield b"x" * (1024 * 1024)
        with patch("starlette.formparsers.SpooledTemporaryFile", side_effect=track):
            response = await self.client.post("/api/tracks/upload", content=chunks(),
                         headers={"Content-Type": "multipart/form-data; boundary=test"})
        self.assertEqual(response.status_code, 413)
        self.assertTrue(files and all(file.closed for file in files))
        server.put_object.assert_not_called()

    async def test_timeout(self):
        from production import UploadLimitMiddleware
        async def chunks():
            await asyncio.sleep(0.03)
            yield b"unused"
        original = server.app.middleware_stack
        server.app.middleware_stack = UploadLimitMiddleware(original or server.app.build_middleware_stack(), seconds=0.01)
        try:
            response = await self.client.post("/api/tracks/upload", content=chunks(), headers={"Content-Type": "multipart/form-data; boundary=test"})
            self.assertEqual(response.status_code, 408)
        finally: server.app.middleware_stack = original

    async def test_wrong_content_type_missing_file_and_parser_abuse(self):
        self.assertEqual((await self.client.post("/api/tracks/upload", json={})).status_code, 415)
        response = await self.client.post("/api/tracks/upload", files={"title": (None, "Test")})
        self.assertEqual(response.status_code, 422)
        for files in ([('file', ('a.wav', wav_bytes())), ('other', ('b.wav', wav_bytes()))],
                      [(f"field{i}", (None, "x")) for i in range(17)],
                      [("title", (None, "x" * (64 * 1024 + 1))) ]):
            response = await self.client.post("/api/tracks/upload", files=files)
            self.assertEqual(response.status_code, 400)
        server.put_object.assert_not_called()


class StorageTests(unittest.TestCase):
    def test_normal_and_404_retry(self):
        good = Mock(status_code=200, content=b"audio", headers={"Content-Type": "audio/wav"})
        good.json.return_value = {"path": "xras/audio/test/a.wav", "size": 5}
        for function, method in ((server.get_object, "get"), (server.put_object, "put")):
            with patch.object(server, "init_storage", return_value="synthetic-only"), \
                    patch.object(server.requests, method, side_effect=[Mock(status_code=404), good]) as request:
                args = ("xras/audio/test/a.wav",) if method == "get" else ("xras/audio/test/a.wav", b"audio", "audio/wav")
                function(*args)
                self.assertEqual(request.call_count, 2)
                self.assertTrue(all(call.kwargs["allow_redirects"] is False for call in request.call_args_list))

    def test_redirects_refused_for_all_credential_operations(self):
        for status in (301, 302, 307, 308):
            for location in ("https://integrations.emergentagent.com/same", "https://other.invalid/", "http://other.invalid/"):
                for method in ("get", "put", "post"):
                    with self.subTest(status=status, method=method), \
                            patch.object(server, "storage_key", "synthetic-only"), \
                            patch.object(server.requests, method, return_value=Mock(status_code=status, headers={"Location": location})) as request:
                        with self.assertRaises(HTTPException) as error:
                            if method == "post": server.init_storage(force=True)
                            elif method == "get": server.get_object("xras/audio/test/a.wav")
                            else: server.put_object("xras/audio/test/a.wav", b"audio", "audio/wav")
                        self.assertEqual(error.exception.status_code, 502)
                        request.assert_called_once()
                        self.assertFalse(request.call_args.kwargs["allow_redirects"])

    def test_network_errors_are_not_retried_or_redirected(self):
        for error in (requests.Timeout(), requests.ConnectionError()):
            with patch.object(server, "storage_key", "synthetic-only"), patch.object(server.requests, "get", side_effect=error) as request:
                with self.assertRaises(type(error)): server.get_object("xras/audio/test/a.wav")
                request.assert_called_once()

    def test_real_http_cross_origin_header_never_arrives(self):
        leaks = []
        class Sink(BaseHTTPRequestHandler):
            def do_GET(self):
                leaks.append(self.headers.get("X-Storage-Key")); self.send_response(200); self.end_headers()
            def log_message(self, *args): pass
        sink = ThreadingHTTPServer(("127.0.0.1", 0), Sink)
        class Origin(Sink):
            def do_GET(self):
                self.send_response(302); self.send_header("Location", f"http://127.0.0.1:{sink.server_port}/"); self.end_headers()
        origin = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
        threads = [threading.Thread(target=item.serve_forever, daemon=True) for item in (sink, origin)]
        for thread in threads: thread.start()
        try:
            with patch.object(server, "storage_key", "synthetic-only"), \
                    patch.object(server, "STORAGE_URL", f"http://127.0.0.1:{origin.server_port}"):
                with self.assertRaises(HTTPException): server.get_object("xras/audio/test/a.wav")
            self.assertEqual(leaks, [])
        finally:
            for item in (sink, origin): item.shutdown(); item.server_close()
            for thread in threads: thread.join()
