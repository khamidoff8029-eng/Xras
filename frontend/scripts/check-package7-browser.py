"""Synthetic device telemetry and XRAS-only quota editing on a clean artifact."""
import importlib.util
import json
from pathlib import Path
import sys
from urllib.parse import urlparse
from playwright.sync_api import expect

spec = importlib.util.spec_from_file_location("browser_base", Path(__file__).with_name("check-package6-browser.py"))
base = importlib.util.module_from_spec(spec); spec.loader.exec_module(base)


def scenario(browser, origin, role, kind):
    kind = {"broadcast": "online", "announcement_targets": "offline", "schedule_fields": "quota"}[kind]
    context = browser.new_context()
    context.add_init_script("localStorage.setItem('xras_auth'," + json.dumps(json.dumps({"token": "synthetic", "user": {
        "id": "staff", "role": role, "name": "Test", "customer_id": "a"}})) + ");")
    page = context.new_page(); errors, writes = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    device = {"id": "dev", "customer_id": "a", "name": "Synthetic device", "activated": True,
        "status": "online" if kind != "offline" else "offline", "volume": 60, "reported_volume": 75,
        "volume_revision": 2, "applied_volume_revision": 1, "playback_state": "playing",
        "current_track_title": "Actual test track", "audio_source": "music", "last_playback_error": "ack"}
    quota = {"limit": 50, "used": 7, "reserved": 1, "remaining": 42, "month": "2026-10",
        "timezone": "Europe/Istanbul", "locale": "tr-TR", "enabled": True}
    def intercept(route):
        path, request = urlparse(route.request.url).path, route.request
        if not path.startswith("/api/"):
            if request.url.startswith(origin): route.continue_()
            else: route.fulfill(status=200, body="")
            return
        if request.method == "OPTIONS": route.fulfill(status=204); return
        if request.method == "PATCH":
            writes.append((path, request.post_data_json)); data = quota
        else:
            data = {"/api/devices": [device], "/api/devices/dev/emergency": quota,
                "/api/customers": [{"id": "a", "name": "Synthetic customer"}], "/api/branches": [], "/api/playlists": []}.get(path, [])
        route.fulfill(status=200, content_type="application/json", body=json.dumps(data), headers={
            "Access-Control-Allow-Origin": origin, "Access-Control-Allow-Headers": "Authorization,Content-Type"})
    page.route("**/*", intercept)
    page.goto(origin + "/cihazlar")
    expect(page.get_by_test_id("device-track-dev")).to_have_text("—" if kind == "offline" else "Actual test track")
    if kind != "offline":
        expect(page.get_by_test_id("device-playback-dev")).to_contain_text("Hata: ack")
        expect(page.get_by_text("Hedef: 60% · Onay bekleniyor", exact=True)).to_be_visible()
    else: expect(page.get_by_test_id("device-playback-dev")).to_have_text("Çevrimdışı")
    page.get_by_test_id("device-emergency-dev").click()
    if role == "xras":
        expect(page.get_by_test_id("emergency-policy-dialog-description")).to_contain_text("Kalan: 42")
        page.get_by_test_id("emergency-policy-dialog-field-limit").fill("75")
        page.get_by_test_id("emergency-policy-dialog-submit").click()
        page.get_by_text("Acil anons politikası güncellendi", exact=True).wait_for()
        assert writes == [("/api/devices/dev/emergency", {"limit": 75, "timezone": "Europe/Istanbul", "locale": "tr-TR", "enabled": True})], writes
    else:
        expect(page.get_by_test_id("emergency-readonly-dialog")).to_contain_text("Kalan: 42 / 50")
        assert not writes
    assert not errors, errors
    context.close(); print("PASS package7 browser", role, kind, flush=True)


base.scenario = scenario
# Reuse the isolated server/browser lifecycle, with three independent scenarios.
if __name__ == "__main__": base.main()
