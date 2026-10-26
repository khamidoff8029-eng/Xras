"""Built UI acceptance with synthetic accounts/API; blocks all external traffic."""
import json
from datetime import datetime, timezone
from pathlib import Path
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect


def main():
    directory = Path(sys.argv[1]).resolve()
    if not (directory / "index.html").is_file(): raise RuntimeError("Built frontend required")
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(directory), **kwargs)
        def do_GET(self):
            if not Path(self.translate_path(self.path)).is_file(): self.path = "/index.html"
            super().do_GET()
        def log_message(self, *args): pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    origin = "http://127.0.0.1:" + str(server.server_port)
    passed = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            try:
                for role in ("xras", "manager"):
                    context = browser.new_context()
                    try:
                        auth = {"token": "synthetic-" + role, "user": {"id": role, "role": role, "name": "Synthetic", "customer_id": "own" if role == "manager" else None}}
                        context.add_init_script("sessionStorage.setItem('xras_auth'," + json.dumps(json.dumps(auth)) + ");")
                        page = context.new_page()
                        page.clock.install()
                        errors, writes = [], []
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        device = {"id": "own-device", "device_uid": "TEST-A", "name": "Device A", "customer_id": "own", "status": "online",
                            "activated": True, "volume": 50, "reported_volume": 50, "music_control_version": 1,
                            "current_track_title": "Track A", "current_track_artist": "Artist A", "next_track_title": "Track B",
                            "active_playlist_name": "Synthetic Playlist", "playback_state": "playing", "music_command": None}
                        foreign = {**device, "id": "other-device", "device_uid": "TEST-B", "name": "Device B", "customer_id": "other"}
                        state = {"reject": False}
                        def route_request(route):
                            request = route.request
                            path = urlparse(request.url).path
                            if not path.startswith("/api/"):
                                if request.url.startswith(origin + "/"): route.continue_()
                                else: route.fulfill(status=200, body="")
                                return
                            headers = {"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Headers": "Authorization,Content-Type",
                                "Access-Control-Allow-Methods": "GET,POST,OPTIONS"}
                            def respond(data, status=200):
                                route.fulfill(status=status, content_type="application/json", headers=headers, body=json.dumps(data))
                            if request.method == "OPTIONS":
                                route.fulfill(status=204, headers=headers)
                                return
                            assert request.headers.get("authorization") == "Bearer synthetic-" + role
                            devices = [device, foreign] if role == "xras" else [device]
                            if path == "/api/devices/own-device/music":
                                body = request.post_data_json
                                writes.append(body)
                                if state["reject"]:
                                    respond({"detail": "Önceki komutun sonucu bekleniyor"}, 409)
                                else:
                                    device["music_command"] = {"id": "command-" + str(len(writes)), **body, "status": "pending", "expires_at": state["expires_at"]}
                                    respond(device["music_command"])
                            elif path == "/api/devices": respond(devices)
                            elif path == "/api/operations/device-telemetry": respond(devices)
                            elif path in ("/api/branches", "/api/playlists", "/api/customers"): respond([])
                            else: raise AssertionError("Unexpected API request: " + path)
                        page.route("**/*", route_request)
                        page.goto(origin + "/cihazlar")
                        control = page.locator('[aria-label="Device A müzik kontrolü"]')
                        expect(control).to_be_visible()
                        expect(page.get_by_test_id("device-row-other-device")).to_have_count(1 if role == "xras" else 0)
                        for text in ("Synthetic Playlist", "Track A", "Artist A", "Track B", "Player sesi: 50%"):
                            expect(control).to_contain_text(text)
                        passed.append(role + ": shared control, metadata, scoped list")
                        for action, label in (("play", "Çal"), ("pause", "Duraklat"), ("next", "Sonraki"), ("previous", "Önceki"), ("volume", "Ses 72%")):
                            state["expires_at"] = datetime.fromtimestamp(page.evaluate("Date.now()") / 1000 + 60, timezone.utc).isoformat()
                            if action == "volume":
                                slider = control.get_by_label("Müzik ses seviyesi")
                                slider.fill("72")
                            control.get_by_role("button", name=label, exact=True).click()
                            expect(control).to_contain_text("Komut bekliyor")
                            expect(control.get_by_role("button", name="Sonraki", exact=True)).to_be_disabled()
                            assert writes[-1]["action"] == action
                            if action == "volume":
                                assert writes[-1]["volume"] == 72
                                device["reported_volume"] = 72
                            device["music_command"]["status"] = "applied"
                            page.clock.fast_forward(11000)
                            expect(control).to_contain_text("Uygulandı")
                        passed.append(role + ": five commands, pending lock, ACK")
                        device["reported_volume"] = 35  # A second panel or the local slider changed it.
                        page.clock.fast_forward(11000)
                        expect(control.get_by_label("Müzik ses seviyesi")).to_have_value("35")
                        passed.append(role + ": acknowledged draft follows later Player volume")
                        device["status"] = "offline"
                        page.clock.fast_forward(11000)
                        expect(control.get_by_role("button", name="Çal", exact=True)).to_be_disabled()
                        device.update(status="online", music_control_version=None)
                        page.clock.fast_forward(11000)
                        expect(control).to_contain_text("Player müzik kontrol güncellemesi gerekli")
                        expect(control.get_by_role("button", name="Çal", exact=True)).to_be_disabled()
                        passed.append(role + ": offline and old Player controls disabled")
                        # A later command must have a later server deadline than
                        # the previous ACK, even when both are now expired.
                        page.clock.fast_forward(61000)
                        expired_at = datetime.fromtimestamp(page.evaluate("Date.now()") / 1000 - 1, timezone.utc).isoformat()
                        device.update(music_control_version=1, music_command={"id": "expired", "status": "dispatched", "expires_at": expired_at})
                        page.clock.fast_forward(11000)
                        expect(control).to_contain_text("Süre doldu; sonuç doğrulanamadı")
                        state["reject"] = True
                        control.get_by_role("button", name="Sonraki", exact=True).click()
                        expect(control.get_by_role("alert")).to_contain_text("Önceki komutun sonucu bekleniyor")
                        count = len(writes)
                        page.clock.fast_forward(22000)
                        assert len(writes) == count, "UI retried a command automatically"
                        assert not errors, errors
                        passed.append(role + ": expiry/error shown, no automatic command retry")
                    finally:
                        context.close()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(3)
    print(json.dumps({"passed": len(passed), "checks": passed}, ensure_ascii=True, indent=2))


if __name__ == "__main__": main()
