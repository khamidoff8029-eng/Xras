"""Owned loopback HTTP acceptance; real Mongo, local storage protocol fixture.

No dotenv, external provider, real credentials, native audio or HTTPS claims.
Run through scripts/check_package6.py, which owns the disposable replica set.
"""
import asyncio
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
import uuid

import httpx
from motor.motor_asyncio import AsyncIOMotorClient
import uvicorn
from tests.audit_support import server, wav_bytes


class NetworkAcceptance(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        uri = os.environ.get("XRAS_TEST_MONGO_URL", "")
        parsed = urlsplit(uri)
        if (parsed.scheme != "mongodb" or parsed.hostname not in ("127.0.0.1", "localhost", "::1")
                or parsed.username or parsed.password or "," in parsed.netloc):
            self.skipTest("Owned loopback replica set required")
        self.mongo = AsyncIOMotorClient(uri, serverSelectionTimeoutMS=3000)
        self.addCleanup(self.mongo.close)
        hello = await self.mongo.admin.command("hello")
        self.assertTrue(hello.get("setName") and hello.get("isWritablePrimary"))
        self.name = "xras_package9_test_" + uuid.uuid4().hex
        self.db = self.mongo[self.name]
        self.addAsyncCleanup(self.mongo.drop_database, self.name)
        db_patch = patch.object(server, "db", self.db)
        db_patch.start(); self.addCleanup(db_patch.stop)
        await self.db.devices.create_index("branch_id", unique=True,
            partialFilterExpression={"branch_id": {"$type": "string"}})
        await self.db.users.insert_one({"id": "acceptance-admin", "email": "test@example.invalid",
            "name": "Synthetic acceptance admin", "role": "xras", "active": True, "token_version": 0,
            "password_hash": server.hash_password("Package9-Synthetic-Test-Only!")})
        self.headers = {"Authorization": "Bearer " + server.create_access_token(
            "acceptance-admin", "test@example.invalid")}
        objects = self.objects = {}
        class StorageHandler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def reply(self, code, payload, content_type="application/json"):
                self.send_response(code); self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload))); self.end_headers()
                self.wfile.write(payload)
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                self.reply(200, b'{"storage_key":"synthetic-local-storage"}')
            def do_PUT(self):
                if self.headers.get("X-Storage-Key") != "synthetic-local-storage":
                    self.reply(403, b'{}'); return
                path = self.path.split("/objects/", 1)[1]
                payload = self.rfile.read(int(self.headers["Content-Length"]))
                objects[path] = payload
                self.reply(200, json.dumps({"path": path, "size": len(payload)}).encode())
            def do_GET(self):
                if self.headers.get("X-Storage-Key") != "synthetic-local-storage":
                    self.reply(403, b'{}'); return
                path = self.path.split("/objects/", 1)[1]
                self.reply(200 if path in objects else 404, objects.get(path, b'{}'), "audio/wav")
        self.storage = ThreadingHTTPServer(("127.0.0.1", 0), StorageHandler)
        self.thread = threading.Thread(target=self.storage.serve_forever, daemon=True)
        self.thread.start()
        self.addAsyncCleanup(self.close_storage)
        for name, value in (("STORAGE_URL", "http://127.0.0.1:%d/storage" % self.storage.server_port),
                            ("storage_key", None)):
            p = patch.object(server, name, value); p.start(); self.addCleanup(p.stop)
        self.port = 0
        await self.start_backend()
        self.addAsyncCleanup(self.stop_backend)
        self.http = httpx.AsyncClient(base_url=self.origin, headers=self.headers, timeout=10)
        self.addAsyncCleanup(self.http.aclose)

    async def close_storage(self):
        await asyncio.to_thread(self.storage.shutdown)
        self.storage.server_close(); self.thread.join(timeout=5)

    async def start_backend(self):
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", self.port)); self.listener.listen(); self.listener.setblocking(False)
        self.port = self.listener.getsockname()[1]
        self.origin = "http://127.0.0.1:%d" % self.port
        self.host = uvicorn.Server(uvicorn.Config(server.app, lifespan="off", log_level="critical", access_log=False))
        self.task = asyncio.create_task(self.host.serve(sockets=[self.listener]))
        async def ready():
            while not self.host.started:
                if self.task.done(): await self.task
                await asyncio.sleep(.01)
        await asyncio.wait_for(ready(), 5)

    async def stop_backend(self):
        self.host.should_exit = True
        await asyncio.wait_for(self.task, 5)
        self.listener.close()

    async def post(self, path, body):
        response = await self.http.post("/api/" + path, json=body)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    async def test_panel_real_pair_upload_playlist_and_player_download(self):
        build = os.environ.get("XRAS_PACKAGE9_FRONTEND_BUILD", "")
        if not build:
            self.skipTest("Explicit clean production frontend artifact not supplied")
        directory = Path(build).resolve()
        self.assertTrue((directory / "index.html").is_file())
        result = await asyncio.to_thread(self.panel_scenario, directory)
        document = await self.db.customers.find_one({"id": result["customer_id"]})
        self.assertEqual(document["name"], "Package9 browser customer")
        player_path = str(Path(__file__).resolve().parents[2] / "windows-player")
        sys.path.insert(0, player_path)
        try:
            from player import Client
            from playback import PlaybackStop, WindowsAudio
        finally:
            sys.path.remove(player_path)
        client = Client(self.origin, result["device"]["api_key"])
        config = await asyncio.to_thread(client.config)
        self.assertEqual(config["customer_id"], result["customer_id"])
        self.assertEqual(config["branch_id"], result["branch_id"])
        listing = await asyncio.to_thread(client.playlist)
        self.assertEqual(listing["playlist"]["id"], result["playlist_id"])
        self.assertEqual(listing["tracks"][0]["id"], result["track_id"])
        with tempfile.TemporaryDirectory(prefix="xras-package9-panel-audio-") as folder:
            downloaded = await asyncio.to_thread(client.download_track, listing["tracks"][0], Path(folder), PlaybackStop())
            self.assertEqual(Path(downloaded).read_bytes(), wav_bytes())
            if os.name == "nt":
                # Actual downloaded WAV reaches Windows MCI; muted, no acoustic claim.
                def native_play():
                    engine = WindowsAudio()
                    try: engine.start(Path(downloaded), 0)
                    finally: engine.close()
                await asyncio.to_thread(native_play)

    def panel_scenario(self, directory):
        """Origin rewrite proxies actual API responses; does not prove HTTPS/CORS."""
        backend_origin = json.loads((directory / "build-meta.json").read_text(encoding="utf-8"))["backendOrigin"]
        parsed_origin = urlsplit(backend_origin)
        if (parsed_origin.scheme != "https" or not parsed_origin.hostname
                or not parsed_origin.hostname.endswith(".invalid") or parsed_origin.username or parsed_origin.password
                or parsed_origin.query or parsed_origin.fragment or parsed_origin.path):
            raise ValueError("Panel acceptance requires a synthetic .invalid backend build")
        from playwright.sync_api import sync_playwright, expect
        class StaticHandler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs): super().__init__(*args, directory=str(directory), **kwargs)
            def log_message(self, *args): pass
            def do_GET(self):
                if not Path(self.translate_path(self.path)).is_file(): self.path = "/index.html"
                super().do_GET()
        static = ThreadingHTTPServer(("127.0.0.1", 0), StaticHandler)
        worker = threading.Thread(target=static.serve_forever, daemon=True); worker.start()
        origin = "http://127.0.0.1:%d" % static.server_port
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel="msedge", headless=True)
                try:
                    page = browser.new_page()
                    def proxy(route):
                        request = route.request
                        if request.url.startswith(backend_origin + "/api/"):
                            if request.method == "OPTIONS":
                                route.fulfill(status=204, headers={"Access-Control-Allow-Origin": origin,
                                    "Access-Control-Allow-Headers": "Authorization,Content-Type",
                                    "Access-Control-Allow-Methods": "GET,POST,PATCH,DELETE"})
                            else:
                                response = route.fetch(url=self.origin + request.url[len(backend_origin):], max_redirects=0)
                                route.fulfill(response=response, headers={**response.headers, "Access-Control-Allow-Origin": origin})
                        elif request.url.startswith(origin): route.continue_()
                        else: route.abort()
                    page.route("**/*", proxy)
                    page.goto(origin + "/giris")
                    page.get_by_test_id("login-email-input").fill("test@example.invalid")
                    page.get_by_test_id("login-password-input").fill("Package9-Synthetic-Test-Only!")
                    with page.expect_response(lambda r: urlsplit(r.url).path == "/api/auth/login") as login:
                        page.get_by_test_id("login-submit-button").click()
                    self.assertEqual(login.value.status, 200)
                    page.goto(origin + "/musteriler")
                    page.get_by_test_id("add-customer-button").click()
                    page.get_by_test_id("customer-form-dialog-field-name").fill("Package9 browser customer")
                    with page.expect_response(lambda r: urlsplit(r.url).path == "/api/customers" and r.request.method == "POST") as created:
                        page.get_by_test_id("customer-form-dialog-submit").click()
                    self.assertEqual(created.value.status, 201)
                    identifier = created.value.json()["id"]
                    expect(page.get_by_test_id("customer-row-" + identifier)).to_be_visible()
                    def select(testid, label):
                        page.get_by_test_id(testid).click()
                        page.get_by_role("option", name=label, exact=True).click()
                    def submit(testid, path, method="POST"):
                        with page.expect_response(lambda r: urlsplit(r.url).path == path and r.request.method == method) as response:
                            page.get_by_test_id(testid).click()
                        self.assertIn(response.value.status, (200, 201))
                        return response.value.json()
                    page.goto(origin + "/subeler")
                    page.get_by_test_id("add-branch-button").click()
                    page.get_by_test_id("branch-form-dialog-field-name").fill("Package9 browser branch")
                    select("branch-form-dialog-field-customer_id", "Package9 browser customer")
                    branch = submit("branch-form-dialog-submit", "/api/branches")
                    page.goto(origin + "/cihazlar")
                    page.get_by_test_id("add-device-button").click()
                    page.get_by_test_id("device-form-dialog-field-name").fill("Package9 browser player")
                    select("device-form-dialog-field-customer_id", "Package9 browser customer")
                    select("device-form-dialog-field-branch_id", "Package9 browser branch")
                    activation = page.get_by_test_id("device-form-dialog-field-activated")
                    if activation.get_attribute("aria-checked") != "true": activation.click()
                    device = submit("device-form-dialog-submit", "/api/devices")
                    expect(page.get_by_test_id("device-api-key-value")).to_have_text(device["api_key"])
                    page.goto(origin + "/muzik")
                    page.get_by_test_id("add-track-button").click()
                    select("track-form-dialog-field-customer_id", "Package9 browser customer")
                    page.get_by_test_id("track-form-dialog-field-title").fill("Package9 browser WAV")
                    page.get_by_test_id("track-form-dialog-field-audio_file").set_input_files({
                        "name": "acceptance.wav", "mimeType": "audio/wav", "buffer": wav_bytes()})
                    track = submit("track-form-dialog-submit", "/api/tracks/upload")
                    page.get_by_test_id("add-playlist-button").click()
                    select("playlist-form-dialog-field-customer_id", "Package9 browser customer")
                    page.get_by_test_id("playlist-form-dialog-field-name").fill("Package9 browser playlist")
                    page.get_by_test_id("playlist-form-dialog-field-track_ids-" + track["id"]).click()
                    active = page.get_by_test_id("playlist-form-dialog-field-active")
                    if active.get_attribute("aria-checked") != "true": active.click()
                    playlist = submit("playlist-form-dialog-submit", "/api/playlists")
                    page.goto(origin + "/cihazlar")
                    page.get_by_test_id("device-edit-" + device["id"]).click()
                    select("device-form-dialog-field-current_playlist_id", "Package9 browser playlist")
                    submit("device-form-dialog-submit", "/api/devices/" + device["id"], "PATCH")
                    return {"customer_id": identifier, "branch_id": branch["id"], "device": device,
                        "playlist_id": playlist["id"], "track_id": track["id"]}
                finally: browser.close()
        finally:
            static.shutdown(); static.server_close(); worker.join(timeout=5)

    async def test_create_upload_playlist_player_restart_revoke_and_concurrency(self):
        customer = await self.post("customers", {"name": "Package9 synthetic customer"})
        cid = customer["id"]
        branch = await self.post("branches", {"name": "Synthetic branch", "customer_id": cid})
        body = {"name": "Synthetic device", "customer_id": cid, "branch_id": branch["id"], "activated": True}
        competing = await asyncio.gather(*(self.http.post("/api/devices", json=body) for _ in range(2)))
        self.assertEqual(sorted(r.status_code for r in competing), [201, 409])
        device = next(r.json() for r in competing if r.status_code == 201)
        player_path = str(Path(__file__).resolve().parents[2] / "windows-player")
        sys.path.insert(0, player_path)
        try:
            from player import Client
            from playback import PlaybackStop
            import preparation  # Load lazy Player dependency before restoring sys.path.
        finally:
            sys.path.remove(player_path)
        client = Client(self.origin, device["api_key"])
        config = await asyncio.to_thread(client.config)
        self.assertEqual((config["customer_id"], config["branch_id"]), (cid, branch["id"]))
        payload = wav_bytes()
        upload = await self.http.post("/api/tracks/upload", data={"title": "Acceptance WAV", "customer_id": cid},
            files={"file": ("acceptance.wav", payload, "audio/wav")})
        self.assertEqual(upload.status_code, 201, upload.text)
        track = upload.json()
        self.assertEqual(self.objects[track["storage_path"]], payload)
        playlist = await self.post("playlists", {"name": "Acceptance playlist", "customer_id": cid, "track_ids": [track["id"]]})
        changed = await self.http.patch("/api/devices/" + device["id"], json={"current_playlist_id": playlist["id"], "volume": 73})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual((await asyncio.to_thread(client.config))["volume"], 73)
        listing = await asyncio.to_thread(client.playlist)
        self.assertEqual(listing["tracks"][0]["id"], track["id"])
        with tempfile.TemporaryDirectory(prefix="xras-package9-audio-") as folder:
            downloaded = await asyncio.to_thread(client.download_track, listing["tracks"][0], Path(folder), PlaybackStop())
            self.assertEqual(Path(downloaded).read_bytes(), payload)
        self.assertEqual(await self.db.files.count_documents({"owner_id": track["id"], "is_deleted": False}), 1)
        announcement = await self.post("announcements", {"name": "Network announcement", "customer_id": cid,
            "target_device_ids": [device["id"]]})
        aid = announcement["id"]
        uploaded_voice = await self.http.post("/api/announcements/" + aid + "/audio",
            files={"file": ("voice.wav", payload, "audio/wav")})
        self.assertEqual(uploaded_voice.status_code, 200, uploaded_voice.text)
        broadcast = await self.http.post("/api/announcements/" + aid + "/broadcast", json={"request_id": "package9-network"})
        self.assertEqual(broadcast.status_code, 200, broadcast.text)
        async def acknowledge_one():
            events = (await asyncio.to_thread(client.announcements))["events"]
            self.assertEqual(len(events), 1)
            event = events[0]
            with tempfile.TemporaryDirectory(prefix="xras-package9-voice-") as folder:
                voice = await asyncio.to_thread(client.download_announcement, event, Path(folder), PlaybackStop())
                self.assertEqual(Path(voice).read_bytes(), payload)
            attempt = uuid.uuid4().hex
            await asyncio.to_thread(client.prepare_delivery, event, attempt)
            started = await asyncio.to_thread(client.delivery_state, event, attempt, "start")
            self.assertTrue(started["can_start"])
            # Protocol completion only; this test does not claim audible announcement playback.
            await asyncio.to_thread(client.delivery_state, event, attempt, "completed")
            self.assertEqual((await asyncio.to_thread(client.announcements))["events"], [])
        await acknowledge_one()
        from tests.test_package6_broadcast import Clock
        clock = patch.object(server, "datetime", Clock)
        with clock:
            await self.post("schedules", {"title": "Network timed announcement", "customer_id": cid,
                "type": "announcement", "ref_id": aid, "start_time": "12:00",
                "timezone": "Europe/Istanbul", "target_device_ids": [device["id"]]})
            await acknowledge_one()
        bearer = await asyncio.to_thread(client.login_staff, "test@example.invalid", "Package9-Synthetic-Test-Only!")
        request_id = uuid.uuid4().hex
        reserved = await asyncio.to_thread(client.reserve_emergency, request_id, "Sentetik test", "tr-TR", bearer)
        self.assertEqual(reserved["status"], "reserved")
        self.assertTrue((await asyncio.to_thread(client.emergency_state, request_id, "start"))["can_start"])
        await asyncio.to_thread(client.emergency_state, request_id, "completed")
        await asyncio.to_thread(client.emergency_state, request_id, "completed")
        self.assertEqual((await asyncio.to_thread(client.emergency_status))["used"], 1)
        await self.stop_backend()
        with self.assertRaises(Exception):
            await asyncio.to_thread(client.config)
        await self.start_backend()
        self.assertEqual((await asyncio.to_thread(client.config))["current_playlist_id"], playlist["id"])
        for collection, identifier in (("customers", cid), ("branches", branch["id"])):
            await self.db[collection].update_one({"id": identifier}, {"$set": {"active": False}})
            rejected = await self.http.get("/api/player/config", headers={"X-Device-Key": device["api_key"], "Authorization": ""})
            self.assertEqual(rejected.status_code, 403, rejected.text)
            await self.db[collection].update_one({"id": identifier}, {"$set": {"active": True}})
        for headers in ({"X-Device-Key": "synthetic-invalid", "Authorization": ""}, {"Authorization": "Bearer invalid"}):
            self.assertEqual((await self.http.get("/api/player/config", headers=headers)).status_code, 401)
        self.assertEqual((await self.http.get("/api/customers", headers={"Authorization": ""})).status_code, 401)
        await self.db.devices.update_one({"id": device["id"]}, {"$set": {"api_key": "synthetic-rotated-key"}})
        self.assertEqual((await self.http.get("/api/player/config", headers={"X-Device-Key": device["api_key"], "Authorization": ""})).status_code, 401)
