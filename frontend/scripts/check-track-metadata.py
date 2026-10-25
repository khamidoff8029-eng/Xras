"""Built upload/edit UI, synthetic files/API only; blocks external traffic."""
import json
from pathlib import Path
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect


def main():
    directory = Path(sys.argv[1]).resolve()
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs): super().__init__(*args, directory=str(directory), **kwargs)
        def do_GET(self):
            if not Path(self.translate_path(self.path)).is_file(): self.path = "/index.html"
            super().do_GET()
        def log_message(self, *args): pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True); worker.start()
    origin = "http://127.0.0.1:" + str(server.server_port)
    passed = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=True)
            try:
                for role in ("xras", "manager"):
                    context = browser.new_context()
                    try:
                        auth = {"token": "synthetic", "user": {"id": role, "role": role, "name": "Test", "customer_id": "own"}}
                        context.add_init_script("sessionStorage.setItem('xras_auth'," + json.dumps(json.dumps(auth)) + ");")
                        page = context.new_page()
                        errors, writes, pending = [], [], []
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        state = {"delay": False}
                        track = {"id": "track", "customer_id": "own", "title": "Original", "artist": "Artist", "album": "Album", "duration": "3:00:00", "has_file": False}
                        def intercept(route):
                            req, path = route.request, urlparse(route.request.url).path
                            if not path.startswith("/api/"):
                                if req.url.startswith(origin + "/"): route.continue_()
                                else: route.fulfill(status=200, body="")
                                return
                            headers = {"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Headers": "Authorization,Content-Type", "Access-Control-Allow-Methods": "GET,POST,PATCH,OPTIONS"}
                            if req.method == "OPTIONS": route.fulfill(status=204, headers=headers); return
                            if path == "/api/tracks/metadata":
                                if state["delay"]: pending.append((route, headers)); return
                                data = {"title": "Detected title", "artist": "Detected artist", "album": "Detected album", "duration": "3:00:00"}
                            elif path == "/api/tracks/upload":
                                body = req.post_data_buffer
                                assert b"Manual title" in body and b"Manual album" in body and b"Manual artist" in body
                                writes.append(path)
                                track.update(title="Manual title", artist="Manual artist", album="Manual album")
                                data = track
                            elif path == "/api/tracks/track" and req.method == "PATCH":
                                assert set(req.post_data_json) == {"title", "artist", "album"}
                                track.update(req.post_data_json); writes.append(path); data = track
                            elif path == "/api/tracks": data = [track]
                            elif path == "/api/customers": data = [{"id": "own", "name": "Own", "active": True}]
                            else: data = []
                            route.fulfill(status=200, content_type="application/json", headers=headers, body=json.dumps(data))
                        page.route("**/*", intercept)
                        page.goto(origin + "/muzik")
                        page.get_by_test_id("add-track-button").click()
                        if role == "xras":
                            page.get_by_test_id("track-form-dialog-field-customer_id").click()
                            page.get_by_role("option", name="Own", exact=True).click()
                        file = {"name": "Long_Set.mp3", "mimeType": "audio/mpeg", "buffer": b"synthetic browser-only payload"}
                        page.get_by_test_id("track-form-dialog-field-audio_file").set_input_files(file)
                        for field, value in (("title", "Detected title"), ("artist", "Detected artist"), ("album", "Detected album"), ("duration", "3:00:00")):
                            expect(page.get_by_test_id("track-form-dialog-field-" + field)).to_have_value(value)
                        for field, value in (("title", "Manual title"), ("artist", "Manual artist"), ("album", "Manual album")):
                            page.get_by_test_id("track-form-dialog-field-" + field).fill(value)
                        page.get_by_test_id("track-form-dialog-submit").click()
                        expect(page.get_by_test_id("track-row-track")).to_contain_text("Manual title")
                        expect(page.get_by_test_id("track-row-track")).to_contain_text("Manual album")
                        page.get_by_test_id("track-edit-track").click()
                        page.get_by_test_id("track-edit-dialog-field-title").fill("Edited after upload")
                        page.get_by_test_id("track-edit-dialog-submit").click()
                        expect(page.get_by_test_id("track-row-track")).to_contain_text("Edited after upload")
                        expect(page.get_by_test_id("track-row-track")).to_contain_text("3:00:00")
                        assert writes == ["/api/tracks/upload", "/api/tracks/track"]
                        passed.append(role + ": autofill, manual overrides, album, edit, same ID and duration")
                        # A delayed metadata response cannot erase typing done meanwhile.
                        page.get_by_test_id("add-track-button").click()
                        state["delay"] = True
                        page.get_by_test_id("track-form-dialog-field-audio_file").set_input_files(file)
                        expect(page.get_by_test_id("track-form-dialog-submit")).to_be_disabled()
                        page.get_by_test_id("track-form-dialog-field-title").fill("Typed during read")
                        assert pending
                        route, headers = pending.pop()
                        route.fulfill(status=200, content_type="application/json", headers=headers,
                            body=json.dumps({"title": "Late title", "artist": "Late artist", "album": "Late album"}))
                        expect(page.get_by_test_id("track-form-dialog-field-artist")).to_have_value("Late artist")
                        expect(page.get_by_test_id("track-form-dialog-field-title")).to_have_value("Typed during read")
                        expect(page.get_by_test_id("track-form-dialog-submit")).to_be_enabled()
                        assert not errors, errors
                        passed.append(role + ": metadata race preserves manual typing and blocks early submit")
                    finally: context.close()
            finally: browser.close()
    finally:
        server.shutdown(); server.server_close(); worker.join(3)
    print(json.dumps({"passed": len(passed), "checks": passed}, indent=2))


if __name__ == "__main__": main()
