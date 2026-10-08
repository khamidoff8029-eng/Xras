"""Package 4 browser contracts with synthetic API; accepts an isolated build directory."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect


def scenario(browser, base, role, kind, failures=0):
    context = browser.new_context()
    context.add_init_script("localStorage.setItem('xras_auth'," + json.dumps(json.dumps({"token": "synthetic-token", "user": {
        "id": "test", "name": "Test", "role": role, "customer_id": "a"}})) + ");")
    page = context.new_page()
    errors, writes, uploads = [], [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    customers = [{"id": cid, "name": "Customer " + cid.upper(), "active": True, "manager_count": 0} for cid in ("a", "b")]
    branches = [{"id": cid + "-branch", "customer_id": cid, "name": "Branch " + cid.upper(), "active": True} for cid in ("a", "b")]
    playlists = [{"id": cid + "-playlist", "customer_id": cid, "name": "Playlist " + cid.upper(), "track_ids": [], "active": True} for cid in ("a", "b")]
    announcements = []
    devices = [{"id": "device", "name": "Device", "device_uid": "SYNTHETIC", "customer_id": "a", "branch_id": "a-branch",
                "current_playlist_id": "a-playlist", "current_playlist": "Playlist A", "volume": 40, "activated": False,
                "status": "online", "ip": {"legacy": "bad"}, "version": ["bad"], "last_seen": None, "playback_state": "retrying", "last_playback_error": "download"}]
    def intercept(route):
        request, data, status = route.request, [], 200
        path = urlparse(request.url).path
        headers = {"Access-Control-Allow-Origin": base, "Access-Control-Allow-Headers": "Authorization, Content-Type",
                   "Access-Control-Allow-Methods": "GET, POST, PATCH, DELETE"}
        if request.method == "OPTIONS": route.fulfill(status=204, headers=headers); return
        if not path.startswith("/api/"):
            if request.url.startswith(base): route.continue_()
            else: route.fulfill(status=200, body="")
            return
        if path.endswith("/audio"):
            uploads.append(path)
            if len(uploads) <= failures: status, data = 500, {"detail": "Synthetic upload failure"}
            else: data = {"ok": True}
        elif request.method in ("POST", "PATCH"):
            writes.append((request.method, path, request.post_data_json))
            if kind in ("branch", "customer", "manager", "schedule", "track") and len(writes) == 1:
                status, data = 500, {"detail": "Synthetic submit failure"}
            else:
                data = {"id": "created", "name": "Test"}
                if path == "/api/announcements" and request.method == "POST":
                    announcements.append({**request.post_data_json, "id": "created", "customer_id": "a"})
        else:
            data = {"/api/customers": customers, "/api/branches": branches, "/api/playlists": playlists,
                    "/api/devices": devices, "/api/announcements": announcements, "/api/tracks": [], "/api/users": []}.get(path, [])
        route.fulfill(status=status, content_type="application/json", body=json.dumps(data), headers=headers)
    page.route("**/*", intercept)
    def select(prefix, field, label):
        page.get_by_test_id(prefix + "-field-" + field).click()
        page.get_by_role("option", name=label, exact=True).click()
    if kind in ("announcement", "announcement_cancel"):
        page.goto(base + "/anonslar"); page.get_by_test_id("upload-announcement-button").click()
        prefix = "announcement-form-dialog"
        if role == "xras": select(prefix, "customer_id", "Customer A")
        page.get_by_test_id(prefix + "-field-name").fill("Kept name")
        page.get_by_test_id(prefix + "-field-audio_file").set_input_files({"name": "synthetic.wav", "mimeType": "audio/wav", "buffer": b"synthetic"})
        for attempt in range(failures + (0 if kind == "announcement_cancel" else 1)):
            page.get_by_test_id(prefix + "-submit").click()
            if attempt < failures:
                page.get_by_text("Synthetic upload failure", exact=True).first.wait_for()
                expect(page.get_by_test_id(prefix + "-submit")).to_be_enabled()
                assert page.get_by_test_id(prefix).is_visible()
                assert page.get_by_test_id(prefix + "-field-name").input_value() == "Kept name"
                assert page.get_by_test_id(prefix + "-field-audio_file").evaluate("e => e.files.length") == 1
                assert page.get_by_test_id(prefix + "-description").is_visible()
                assert page.get_by_text("Anons oluşturuldu", exact=True).count() == 0
                if role == "xras": assert page.get_by_test_id(prefix + "-field-customer_id").is_disabled()
            else: page.get_by_test_id(prefix).wait_for(state="hidden")
        creates = [w for w in writes if w[0] == "POST"]
        assert len(creates) == 1 and creates[0][2]["active"] is False
        assert uploads == ["/api/announcements/created/audio"] * (failures + (0 if kind == "announcement_cancel" else 1))
        assert all(w[1] == "/api/announcements/created" for w in writes if w[0] == "PATCH")
        if kind == "announcement_cancel":
            page.get_by_test_id(prefix + "-cancel").click()
            page.get_by_test_id(prefix).wait_for(state="hidden")
            page.get_by_text("Kept name", exact=True).wait_for()
            assert page.get_by_text("Pasif", exact=True).is_visible()
            assert len(writes) == 1 and announcements[0]["active"] is False
        else: assert writes[-1][2] == {"active": True}
    elif kind in ("branch", "customer", "manager", "schedule", "track"):
        page.goto(base + {"branch": "/subeler", "schedule": "/zamanlama", "track": "/muzik"}.get(kind, "/musteriler"))
        page.get_by_test_id("schedule-announcement-button" if kind == "schedule" else "add-" + kind + "-button").click()
        prefix = kind + "-form-dialog"
        name_field = "title" if kind in ("schedule", "track") else "name"
        page.get_by_test_id(prefix + "-field-" + name_field).fill("Kept name")
        if (kind in ("branch", "schedule", "track") and role == "xras") or kind == "manager": select(prefix, "customer_id", "Customer A")
        if kind == "schedule":
            select(prefix, "ref_id", "Playlist A")
            page.get_by_test_id(prefix + "-field-start_time").fill("08:00")
        if kind == "manager":
            page.get_by_test_id(prefix + "-field-email").fill("synthetic@example.invalid")
            page.get_by_test_id(prefix + "-field-password").fill("synthetic-test-password")
        page.get_by_test_id(prefix + "-submit").click()
        page.get_by_text("Synthetic submit failure", exact=True).wait_for()
        assert page.get_by_test_id(prefix).is_visible()
        assert page.get_by_test_id(prefix + "-field-" + name_field).input_value() == "Kept name"
        for text in ("Şube oluşturuldu", "Müşteri oluşturuldu", "Yönetici hesabı oluşturuldu"):
            assert page.get_by_text(text, exact=True).count() == 0
        page.get_by_test_id(prefix + "-submit").click()
        page.get_by_test_id(prefix).wait_for(state="hidden")
        assert len(writes) == 2
    elif kind == "device_create":
        page.goto(base + "/cihazlar"); page.get_by_test_id("add-device-button").click()
        prefix = "device-form-dialog"
        select(prefix, "customer_id", "Customer A")
        select(prefix, "branch_id", "Branch A")
        select(prefix, "customer_id", "Customer B")
        assert "Atamayı kaldır" in page.get_by_test_id(prefix + "-field-branch_id").inner_text()
        page.get_by_test_id(prefix + "-field-branch_id").click()
        assert page.get_by_role("option", name="Branch A", exact=True).count() == 0
        page.get_by_role("option", name="Branch B", exact=True).click()
        page.get_by_test_id(prefix + "-field-name").fill("New device")
        page.get_by_test_id(prefix + "-submit").click(); page.get_by_test_id(prefix).wait_for(state="hidden")
        assert writes[0][2]["customer_id"] == "b" and writes[0][2]["branch_id"] == "b-branch"
    elif kind == "device":
        page.goto(base + "/cihazlar"); page.get_by_test_id("device-row-device").wait_for()
        assert "Tekrar deneniyor" in page.get_by_test_id("device-playback-device").inner_text()
        assert page.locator(".eq-bar").count() == 0
        page.get_by_test_id("devices-search-input").fill("Device")
        page.get_by_test_id("device-edit-device").click()
        prefix = "device-form-dialog"
        for field, forbidden in (("branch_id", "Branch B"), ("current_playlist_id", "Playlist B")):
            page.get_by_test_id(prefix + "-field-" + field).click()
            assert page.get_by_role("option", name=forbidden, exact=True).count() == 0
            page.get_by_role("option", name="Atamayı kaldır", exact=True).click()
        page.get_by_test_id(prefix + "-submit").click(); page.get_by_test_id(prefix).wait_for(state="hidden")
        assert writes[0][2]["branch_id"] is None and writes[0][2]["current_playlist_id"] is None
    elif kind == "music":
        page.goto(base + "/muzik")
        button = page.locator('button[title="Toplu yayın henüz desteklenmiyor. Cihaz ekranından playlist atayın."]').first
        button.wait_for(); assert button.is_disabled(); assert not writes
    assert not errors, errors
    context.close()
    print("PASS package4 browser", role, kind, "failures=" + str(failures))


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
                    for failures in (0, 1, 2): scenario(browser, base="http://127.0.0.1:" + str(server.server_port), role=role, kind="announcement", failures=failures)
                    scenario(browser, "http://127.0.0.1:" + str(server.server_port), role, "announcement_cancel", failures=1)
                    for kind in ("branch", "device", "music", "schedule", "track"): scenario(browser, "http://127.0.0.1:" + str(server.server_port), role, kind)
                for kind in ("customer", "manager", "device_create"): scenario(browser, "http://127.0.0.1:" + str(server.server_port), "xras", kind)
            finally: browser.close()
    finally: server.shutdown(); server.server_close(); worker.join(3)


if __name__ == "__main__": main()
