"""Package 6 UI acceptance on an isolated artifact with wholly synthetic APIs."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect


def scenario(browser, base, role, kind):
    context = browser.new_context()
    context.add_init_script("sessionStorage.setItem('xras_auth'," + json.dumps(json.dumps({"token": "synthetic", "user": {
        "id": "test", "role": role, "name": "Test", "customer_id": "a"}})) + ");")
    page = context.new_page()
    errors, writes = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    customers = [{"id": c, "name": "Customer " + c.upper()} for c in ("a", "b")]
    branches = [{"id": c + "-branch", "customer_id": c, "name": "Branch " + c.upper()} for c in ("a", "b")]
    devices = [{"id": c + "-device", "customer_id": c, "name": "Device " + c.upper()} for c in ("a", "b")]
    announcements = [{"id": "ann", "customer_id": "a", "name": "Test", "active": True, "has_file": True, "target_branch_ids": [], "target_device_ids": [], "priority": 5},
        {"id": "inactive", "customer_id": "a", "name": "Inactive", "active": False, "has_file": True},
        {"id": "no-file", "customer_id": "a", "name": "No File", "active": True, "has_file": False}]
    playlists = [{"id": "playlist", "customer_id": "a", "name": "Playlist A", "active": True}]
    schedules = [{"id": "schedule", "customer_id": "a", "title": "Test Schedule", "type": "playlist", "ref_id": "playlist",
        "start_time": "12:00", "end_time": None, "timezone": "Europe/Istanbul", "priority": 5, "active": True}]
    def intercept(route):
        request, path = route.request, urlparse(route.request.url).path
        if not path.startswith("/api/"):
            if request.url.startswith(base): route.continue_()
            else: route.fulfill(status=200, body="")
            return
        if request.method == "OPTIONS": route.fulfill(status=204); return
        status = 200
        if request.method in ("POST", "PATCH"):
            writes.append((path, request.post_data_json))
            if kind == "broadcast" and len(writes) == 1:
                status, data = 500, {"detail": "Synthetic broadcast failure"}
            else:
                data = {"queued": True, "id": "synthetic"}
        else:
            data = {"/api/customers": customers, "/api/branches": branches, "/api/devices": devices,
                "/api/announcements": announcements, "/api/playlists": playlists, "/api/schedules": schedules}.get(path, [])
        route.fulfill(status=status, content_type="application/json", body=json.dumps(data), headers={
            "Access-Control-Allow-Origin": base, "Access-Control-Allow-Headers": "Authorization,Content-Type"})
    page.route("**/*", intercept)
    if kind == "broadcast":
        page.goto(base + "/anonslar")
        expect(page.get_by_test_id("broadcast-announcement-inactive")).to_be_disabled()
        expect(page.get_by_test_id("broadcast-announcement-no-file")).to_be_disabled()
        page.get_by_test_id("broadcast-announcement-ann").click()
        page.get_by_text("Synthetic broadcast failure", exact=True).wait_for()
        page.get_by_test_id("broadcast-announcement-ann").click()
        page.get_by_text("Anons hedef cihazlar için sıraya alındı. Çevrimdışı cihazlar 5 dakika içinde bağlanmalı.", exact=True).wait_for()
        assert len(writes) == 2
        assert writes[0][0] == writes[1][0] == "/api/announcements/ann/broadcast"
        assert writes[0][1]["request_id"] == writes[1][1]["request_id"]
    elif kind == "announcement_targets":
        page.goto(base + "/anonslar"); page.get_by_test_id("announcement-edit-ann").click()
        prefix = "announcement-form-dialog"
        expect(page.get_by_test_id(prefix + "-field-target_device_ids-a-device")).to_be_visible()
        assert page.get_by_test_id(prefix + "-field-target_device_ids-b-device").count() == 0
        page.get_by_test_id(prefix + "-field-target_device_ids-a-device").click()
        page.get_by_test_id(prefix + "-submit").click()
        page.get_by_test_id(prefix).wait_for(state="hidden")
        assert writes[0][1]["target_device_ids"] == ["a-device"]
    elif kind == "schedule_fields":
        page.goto(base + "/zamanlama")
        page.get_by_test_id("schedule-row-schedule").wait_for()
        assert page.get_by_test_id("schedule-row-schedule").locator("div[title]").evaluate("e => e.style.width") == "50%"
        page.get_by_test_id("schedule-edit-schedule").click()
        prefix = "schedule-form-dialog"
        expect(page.get_by_test_id(prefix + "-field-timezone")).to_have_value("Europe/Istanbul")
        assert page.get_by_test_id(prefix + "-field-target_device_ids-b-device").count() == 0
        page.get_by_test_id(prefix + "-field-timezone").fill("Europe/Berlin")
        page.get_by_test_id(prefix + "-field-priority").fill("9")
        page.get_by_test_id(prefix + "-field-target_device_ids-a-device").click()
        page.get_by_test_id(prefix + "-submit").click()
        page.get_by_test_id(prefix).wait_for(state="hidden")
        assert writes[0][1]["timezone"] == "Europe/Berlin" and writes[0][1]["priority"] == 9
        assert writes[0][1]["target_device_ids"] == ["a-device"]
    assert not errors, errors
    context.close()
    print("PASS package6 browser", role, kind, flush=True)


def main():
    directory = str(Path(sys.argv[1]).resolve())
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs): super().__init__(*args, directory=directory, **kwargs)
        def do_GET(self):
            if not Path(self.translate_path(self.path)).is_file(): self.path = "/index.html"
            super().do_GET()
        def log_message(self, *args): pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True); worker.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=True)
            try:
                for role in ("xras", "manager"):
                    for kind in ("broadcast", "announcement_targets", "schedule_fields"):
                        scenario(browser, "http://127.0.0.1:" + str(server.server_port), role, kind)
            finally: browser.close()
    finally: server.shutdown(); server.server_close(); worker.join()


if __name__ == "__main__": main()
