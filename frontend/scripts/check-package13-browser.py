"""Built frontend, fake clock and synthetic API only; no live service/database."""
import json
from pathlib import Path
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect


directory = str(Path(sys.argv[1]).resolve())


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=directory, **kwargs)
    def do_GET(self):
        if not Path(self.translate_path(self.path)).is_file():
            self.path = "/index.html"
        super().do_GET()
    def log_message(self, *args):
        pass


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
worker = threading.Thread(target=server.serve_forever, daemon=True)
worker.start()
base = "http://127.0.0.1:" + str(server.server_port)
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        try:
            for role in ("xras", "manager"):
                context = browser.new_context()
                auth = {"token": "synthetic", "user": {"id": "test", "role": role, "name": "Test", "customer_id": "a"}}
                context.add_init_script('sessionStorage.setItem("xras_auth",' + json.dumps(json.dumps(auth)) + ');')
                page = context.new_page()
                page.clock.install()
                state = {"health": "ready", "offline": False, "failure": False, "phase": "sent", "acknowledged": False}
                errors, writes, full_reads, telemetry_reads = [], [], [], []
                page.on("pageerror", lambda e: errors.append(str(e)))
                def route_api(route):
                    req = route.request
                    path = urlparse(req.url).path
                    if not path.startswith("/api/"):
                        if req.url.startswith(base): route.continue_()
                        else: route.fulfill(status=200, body="")
                        return
                    headers = {"Access-Control-Allow-Origin": base, "Access-Control-Allow-Headers": "Authorization,Content-Type",
                               "Access-Control-Allow-Methods": "GET,POST,OPTIONS"}
                    if req.method == "OPTIONS":
                        route.fulfill(status=204, headers=headers)
                        return
                    if state["failure"] and path in ("/api/devices", "/api/operations/status", "/api/operations/device-telemetry"):
                        route.fulfill(status=503, headers=headers, content_type="application/json", body='{"detail":"synthetic outage"}')
                        return
                    devices = [{"id": "d", "name": "Test Device", "customer_id": "a", "activated": True,
                                "status": "offline" if state["offline"] else "online", "volume": 50,
                                "reported_volume": 75 if state["acknowledged"] else 50,
                                "volume_revision": 1, "applied_volume_revision": 1 if state["acknowledged"] else 0,
                                "playback_state": "playing", "audio_source": "music",
                                "current_track_title": "Updated track" if state["acknowledged"] else "Old track"}]
                    records = {"id": "delivery", "device_id": "d", "event_id": "event", "status": state["phase"],
                               "attempts": 3 if state["phase"] == "failed" else 1}
                    if path == "/api/operations/device-telemetry":
                        body = json.loads(req.post_data)
                        assert 1 <= len(body["device_ids"]) <= 500
                        telemetry_reads.append(body)
                        data = devices
                    elif req.method == "POST":
                        assert path == "/api/announcements/a/broadcast"
                        writes.append(json.loads(req.post_data))
                        data = {"queued": True}
                    else:
                        if path == "/api/devices": full_reads.append(req.url)
                        data = {
                            "/api/dashboard/summary": {"total_customers": 1, "total_branches": 1, "online_devices": int(not state["offline"]), "offline_devices": int(state["offline"])},
                            "/api/devices": devices,
                            "/api/customers": [{"id": "a", "name": "Customer A"}],
                            "/api/branches": [], "/api/playlists": [], "/api/schedules": [],
                            "/api/announcements": [{"id": "a", "customer_id": "a", "name": "Test Announcement", "active": True, "has_file": True, "priority": 5}],
                            "/api/operations/status": {"health": {"status": state["health"], "checks": {"database": True, "storage": state["health"] == "ready"}},
                                "alerts": [{"id": "offline:d", "kind": "device_offline", "name": "Test Device"}] if state["offline"] else [], "truncated": False},
                            "/api/operations/audit": [{"created_at": "2026-10-10", "action": "update_device", "resource_id": "d", "outcome": "success"}],
                            "/api/announcements/a/deliveries": {"records": [records, {**records, "id": "late-delivery", "device_id": "late-device"}],
                                "latest_publication": {"event_id": "event", "total": 1, "rows": [records]}},
                        }.get(path, [])
                    route.fulfill(status=200, headers=headers, content_type="application/json", body=json.dumps(data))
                page.route("**/*", route_api)
                try:
                    page.goto(base + "/")
                    expect(page.get_by_test_id("dashboard-health")).to_have_text("Sistem hazır")
                    state["health"] = "unavailable"
                    state["offline"] = True
                    page.clock.fast_forward(16000)
                    expect(page.get_by_test_id("dashboard-health")).to_have_text("Servis sorunu")
                    expect(page.get_by_test_id("operation-alerts")).to_contain_text("Cihazdan bağlantı bilgisi alınamıyor")
                    expect(page.get_by_test_id("dashboard-device-row-d")).to_contain_text("Çevrimdışı")
                    state["failure"] = True
                    page.clock.fast_forward(16000)
                    expect(page.get_by_test_id("dashboard-health")).to_have_text("Bağlantı hatası")
                    state.update(health="ready", failure=False, offline=False)
                    page.clock.fast_forward(16000)
                    expect(page.get_by_test_id("dashboard-health")).to_have_text("Sistem hazır")
                    page.get_by_role("button", name="İşlem geçmişi göster").click()
                    expect(page.get_by_test_id("audit-history")).to_contain_text("Başarılı")
                    print("PASS Package 13 dashboard health/outage/recovery/tenant audit:", role, flush=True)
                    page.locator('a[href="/cihazlar"]').first.click()
                    expect(page.get_by_test_id("device-row-d")).to_be_visible()
                    before_poll = len(full_reads)
                    state["failure"] = True
                    page.clock.fast_forward(11000)
                    expect(page.get_by_test_id("devices-connection-error")).to_be_visible()
                    state.update(failure=False, offline=True)
                    page.clock.fast_forward(11000)
                    expect(page.get_by_test_id("devices-connection-error")).to_have_count(0)
                    expect(page.get_by_test_id("device-row-d")).to_contain_text("Çevrimdışı")
                    state.update(offline=False, acknowledged=True)
                    page.clock.fast_forward(11000)
                    expect(page.get_by_test_id("device-row-d")).to_contain_text("75%")
                    expect(page.get_by_test_id("device-track-d")).to_have_text("Updated track")
                    expect(page.get_by_test_id("device-row-d")).not_to_contain_text("Onay bekleniyor")
                    assert len(full_reads) == before_poll and telemetry_reads, "Polling downloaded the full list"
                    print("PASS Package 13 device polling/error recovery:", role, flush=True)
                    page.locator('a[href="/anonslar"]').first.click()
                    page.get_by_test_id("broadcast-announcement-a").click()
                    history = page.get_by_test_id("delivery-history-a")
                    expect(history).to_contain_text("Gönderildi; cihaz onayı bekleniyor")
                    expect(history).to_contain_text("late-device:")
                    expect(history.locator("p").filter(has_text="Test Device:")).to_have_count(1)
                    for phase, text in (("started", "Başladı"), ("completed", "Tamamlandı (cihaz onayı)"),
                                        ("uncertain", "Sonuç belirsiz; otomatik tekrar yok"), ("failed", "Başarısız")):
                        state["phase"] = phase
                        page.clock.fast_forward(11000)
                        expect(history).to_contain_text(text)
                    expect(history).to_contain_text("3/3 deneme")
                    assert len(writes) == 1 and writes[0].get("request_id")
                    assert not errors, errors
                    print("PASS Package 13 announcement ACK visibility/no automatic POST retry:", role, flush=True)
                finally:
                    context.close()
        finally:
            browser.close()
finally:
    server.shutdown()
    server.server_close()
    worker.join(3)
