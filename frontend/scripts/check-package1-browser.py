"""Current-source browser regressions; temporary bundle, fully mocked API, no credentials."""
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
from pathlib import Path
import subprocess
import tempfile
import threading
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

FRONTEND = Path(__file__).resolve().parents[1]


def check_form(browser, base, role, kind, edit=False):
    context = browser.new_context()
    context.add_init_script("localStorage.setItem('xras_auth'," + json.dumps(json.dumps({
        "token": "test-token", "user": {"id": "test", "name": "Test", "role": role, "customer_id": "a"}})) + ");")
    page = context.new_page()
    page.clock.set_fixed_time(datetime(2026, 10, 7, 12))
    errors, writes, customer_reads = [], [], []
    context.add_init_script("window.__cspViolations=[]; addEventListener('securitypolicyviolation', e => window.__cspViolations.push(e.effectiveDirective));")
    page.on("pageerror", lambda error: errors.append(str(error)))
    customers = [{"id": cid, "name": "Customer " + cid.upper()} for cid in ("a", "b")]
    branches = [{"id": cid + "-branch", "customer_id": cid, "name": "Branch " + cid.upper()} for cid in ("a", "b")]
    playlists = [{"id": cid + "-playlist", "customer_id": cid, "name": "Playlist " + cid.upper()} for cid in ("a", "b")]
    announcements = [{"id": cid + "-ann", "customer_id": cid, "name": "Announcement " + cid.upper(), "active": True} for cid in ("a", "b")]
    schedules = [
        {"id": "today", "title": "Today", "active": True, "type": "playlist", "date": "2026-10-07", "days": [], "start_time": "08:15", "end_time": "09:45"},
        {"id": "other-date", "title": "Other", "active": True, "type": "playlist", "date": "2026-10-08", "days": [], "start_time": "08:00"},
        {"id": "weekday", "title": "Wednesday", "active": True, "type": "playlist", "days": ["Çar"], "start_time": "12:30"},
        {"id": "wrong-day", "title": "Monday", "active": True, "type": "playlist", "days": ["Pzt"], "start_time": "12:00"},
    ]
    for schedule in schedules: schedule["customer_id"] = "a"
    def intercept(route):
        request = route.request
        path = urlparse(request.url).path
        if request.method == "OPTIONS":
            route.fulfill(status=204, headers={"Access-Control-Allow-Origin": base,
                "Access-Control-Allow-Headers": "Authorization, Content-Type",
                "Access-Control-Allow-Methods": "GET, POST, PATCH, DELETE"})
            return
        if path.startswith("/api/"):
            data = []
            if request.method in ("POST", "PATCH"):
                writes.append((path, request.post_data_json))
                data = {"id": "created"}
            elif path == "/api/customers":
                customer_reads.append(path)
                assert role == "xras"
                data = customers
            elif path == "/api/branches": data = branches
            elif path == "/api/playlists": data = playlists
            elif path == "/api/announcements": data = announcements if kind == "schedule" else (announcements[:1] if edit else [])
            elif path == "/api/schedules": data = schedules
            route.fulfill(status=200, content_type="application/json", body=json.dumps(data),
                          headers={"Access-Control-Allow-Origin": base, "Access-Control-Allow-Headers": "Authorization, Content-Type"})
        elif request.url.startswith(base): route.continue_()
        else: route.fulfill(status=200, body="")
    page.route("**/*", intercept)
    page.goto(base + ("/zamanlama" if kind == "schedule" else "/anonslar"))
    if kind == "schedule":
        page.get_by_test_id("schedule-row-today").wait_for()
        assert page.get_by_test_id("schedule-row-other-date").count() == 0
        assert page.get_by_test_id("schedule-row-wrong-day").count() == 0
        assert page.get_by_test_id("schedule-row-weekday").count() == 1
        bar = page.get_by_test_id("schedule-row-today").locator("[title]")
        assert "08:15 - 09:45" in bar.get_attribute("title")
        assert abs(float(bar.evaluate("e => parseFloat(e.style.left)")) - 495 / 1440 * 100) < 0.001
        assert abs(float(bar.evaluate("e => parseFloat(e.style.width)")) - 90 / 1440 * 100) < 0.001
        calendar = page.get_by_test_id("schedule-calendar")
        calendar.locator("button").filter(has_text=re.compile(r"^8$")).click()
        page.get_by_test_id("schedule-row-other-date").wait_for()
        assert page.get_by_test_id("schedule-row-today").count() == 0
        assert page.get_by_test_id("schedule-row-weekday").count() == 0
        calendar.locator("button").filter(has_text=re.compile(r"^7$")).click()
        page.get_by_test_id("schedule-row-today").wait_for()
    trigger = ("schedule-edit-today" if kind == "schedule" else "announcement-edit-a-ann") if edit else (
        "schedule-announcement-button" if kind == "schedule" else "upload-announcement-button")
    page.get_by_test_id(trigger).click()
    prefix = "schedule-form-dialog" if kind == "schedule" else "announcement-form-dialog"
    def select(field, label):
        page.get_by_test_id(prefix + "-field-" + field).click()
        page.get_by_role("option", name=label, exact=True).click()
    customer = page.get_by_test_id(prefix + "-field-customer_id")
    if role == "xras" and not edit:
        page.get_by_test_id(prefix + "-submit").click()
        try:
            page.get_by_text("Lütfen müşteri seçin.", exact=True).wait_for(timeout=5000)
        except Exception:
            print("Browser diagnostic:", errors, page.locator("body").inner_text()[-1800:])
            raise
        assert not writes and page.get_by_test_id(prefix).is_visible()
        select("customer_id", "Customer A")
    else:
        assert customer.count() == 0
        if role == "manager": assert not customer_reads
    branch_a = page.get_by_test_id(prefix + "-field-target_branch_ids-a-branch")
    assert page.get_by_test_id(prefix + "-field-target_branch_ids-b-branch").count() == 0
    branch_a.click()
    if kind == "schedule":
        select("ref_id", "Playlist A")
        select("type", "Anons")
        assert "Playlist A" not in page.get_by_test_id(prefix + "-field-ref_id").inner_text()
        page.get_by_test_id(prefix + "-field-ref_id").click()
        assert page.get_by_role("option", name="Playlist A", exact=True).count() == 0
        page.get_by_role("option", name="Announcement A", exact=True).click()
        select("type", "Çalma Listesi")
        assert "Announcement A" not in page.get_by_test_id(prefix + "-field-ref_id").inner_text()
        select("ref_id", "Playlist A")
    if role == "xras" and not edit:
        select("customer_id", "Customer B")
        assert branch_a.count() == 0
        select("customer_id", "Customer A")
        assert branch_a.get_attribute("aria-checked") == "false"
        branch_a.click()
        if kind == "schedule":
            assert "Playlist A" not in page.get_by_test_id(prefix + "-field-ref_id").inner_text()
            select("ref_id", "Playlist A")
    page.get_by_test_id(prefix + "-field-" + ("title" if kind == "schedule" else "name")).fill("Test")
    if kind == "schedule":
        assert page.get_by_test_id(prefix + "-field-date").input_value() == "2026-10-07"
        page.get_by_test_id(prefix + "-field-start_time").fill("08:15")
        page.get_by_test_id(prefix + "-field-end_time").fill("08:00")
        page.get_by_test_id(prefix + "-submit").click()
        page.get_by_text("Geçerli başlangıç ve aynı gün içinde daha geç bir bitiş saati seçin.", exact=True).wait_for()
        assert not writes
        page.get_by_test_id(prefix + "-field-end_time").fill("09:45")
    page.get_by_test_id(prefix + "-submit").click()
    page.get_by_test_id(prefix).wait_for(state="hidden")
    assert len(writes) == 1
    payload = writes[0][1]
    assert payload["target_branch_ids"] == ["a-branch"]
    assert payload.get("customer_id") == ("a" if role == "xras" and not edit else None)
    if kind == "schedule": assert payload["type"] == "playlist" and payload["ref_id"] == "a-playlist"
    page.goto(base + "/ayarlar")
    assert page.get_by_test_id("settings-profile-save-btn").is_disabled()
    assert page.get_by_test_id("settings-name-input").is_disabled()
    page.get_by_test_id("settings-tab-security").click()
    assert page.get_by_test_id("settings-security-save-btn").is_disabled()
    page.goto(base + "/giris")
    assert page.get_by_test_id("remember-me-checkbox").count() == 0
    assert page.get_by_test_id("forgot-password-link").count() == 0
    assert page.get_by_test_id("login-session-note").is_visible()
    assert not errors, errors
    assert not page.evaluate("window.__cspViolations"), "Unexpected CSP violation"
    context.close()
    print(f"PASS package1 browser role={role} kind={kind} edit={edit}")


def main():
    with tempfile.TemporaryDirectory(prefix="xras-package1-preview-") as directory:
        if "--production-dir" in os.sys.argv:
            directory = str(Path(os.sys.argv[os.sys.argv.index("--production-dir") + 1]).resolve())
        else:
            subprocess.run(["node", str(FRONTEND / "scripts/package1-preview.cjs"), directory], check=True, cwd=FRONTEND)
        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs): super().__init__(*args, directory=directory, **kwargs)
            def do_GET(self):
                if not Path(self.translate_path(self.path)).is_file(): self.path = "/index.html"
                super().do_GET()
            def log_message(self, *args): pass
            def end_headers(self):
                self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
                super().end_headers()
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            if "--csp-only" in os.sys.argv:
                os.environ["XRAS_FRONTEND_TEST_URL"] = base
                subprocess.run([os.sys.executable, "-B", str(FRONTEND / "scripts/check-package2-csp.py")], check=True)
                return
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="msedge", headless=True)
                try:
                    for role in ("xras", "manager"):
                        for kind in ("announcement", "schedule"): check_form(browser, base, role, kind)
                    for kind in ("announcement", "schedule"): check_form(browser, base, "xras", kind, edit=True)
                    os.environ["XRAS_FRONTEND_TEST_URL"] = base
                    for name in (() if "--package-only" in os.sys.argv else (
                            "check-device-create.py", "check-login-runtime.py", "check-playlist-create.py")):
                        subprocess.run([os.sys.executable, "-B", str(FRONTEND / "scripts" / name)], check=True)
                    if "--production-dir" in os.sys.argv:
                        subprocess.run([os.sys.executable, "-B", str(FRONTEND / "scripts/check-package2-csp.py")], check=True)
                finally: browser.close()
        finally:
            server.shutdown(); server.server_close(); thread.join()


if __name__ == "__main__": main()
