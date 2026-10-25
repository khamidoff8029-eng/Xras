"""Password visibility acceptance against a built UI and synthetic API only."""
import json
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
        def __init__(self, *args, **kwargs): super().__init__(*args, directory=str(directory), **kwargs)
        def do_GET(self):
            if not Path(self.translate_path(self.path)).is_file(): self.path = "/index.html"
            super().do_GET()
        def log_message(self, *args): pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    origin = "http://127.0.0.1:" + str(server.server_port)
    synthetic_password = "Synthetic-Visibility-Only-123!"
    passed = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            try:
                for screen, viewport in (("desktop", {"width": 1440, "height": 1000}), ("mobile", {"width": 390, "height": 844})):
                    for role in ("xras", "manager"):
                        context = browser.new_context(viewport=viewport)
                        try:
                            page = context.new_page()
                            errors, writes = [], []
                            page.on("pageerror", lambda error: errors.append(str(error)))
                            def intercept(route):
                                request, path = route.request, urlparse(route.request.url).path
                                if not path.startswith("/api/"):
                                    if request.url.startswith(origin + "/"): route.continue_()
                                    else: route.fulfill(status=200, body="")
                                    return
                                headers = {"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Headers": "Authorization,Content-Type",
                                    "Access-Control-Allow-Methods": "GET,POST,PATCH,OPTIONS"}
                                if request.method == "OPTIONS":
                                    route.fulfill(status=204, headers=headers)
                                    return
                                status, data = 200, []
                                if request.method in ("POST", "PATCH"):
                                    writes.append((path, request.post_data_json))
                                    assert path in ("/api/auth/login", "/api/users/first"), "Unexpected write"
                                    if path == "/api/auth/login": status, data = 401, {"detail": "Sentetik giriş testi"}
                                    else: data = {"id": "first"}
                                elif path == "/api/customers": data = [{"id": "a", "name": "Synthetic A", "active": True}]
                                elif path == "/api/customers/a/managers":
                                    data = [{"id": "first", "name": "First", "email": "first@example.invalid", "active": True},
                                            {"id": "second", "name": "Second", "email": "second@example.invalid", "active": True}]
                                route.fulfill(status=status, headers=headers, content_type="application/json", body=json.dumps(data))
                            page.route("**/*", intercept)
                            def toggle(testid): return page.get_by_test_id(testid + "-visibility-toggle")
                            def hidden(testid):
                                expect(page.get_by_test_id(testid)).to_have_attribute("type", "password")
                                expect(toggle(testid)).to_have_attribute("aria-pressed", "false")
                                expect(toggle(testid)).to_have_attribute("aria-label", "Şifreyi göster")
                            def visible(testid):
                                expect(page.get_by_test_id(testid)).to_have_attribute("type", "text")
                                expect(toggle(testid)).to_have_attribute("aria-pressed", "true")
                                expect(toggle(testid)).to_have_attribute("aria-label", "Şifreyi gizle")
                            def secure():
                                assert synthetic_password not in page.url
                                assert synthetic_password not in page.evaluate("JSON.stringify([localStorage, sessionStorage])")
                            page.goto(origin + "/giris")
                            login_id = "login-password-input"
                            hidden(login_id)
                            expect(toggle(login_id)).to_have_attribute("type", "button")
                            expect(toggle(login_id)).to_have_attribute("aria-controls", "password")
                            toggle(login_id).click(); visible(login_id)  # Empty input.
                            toggle(login_id).focus(); toggle(login_id).press("Space"); hidden(login_id)
                            page.get_by_test_id(login_id).fill(synthetic_password)
                            toggle(login_id).press("Enter"); visible(login_id)
                            expect(page.get_by_test_id(login_id)).to_have_value(synthetic_password)
                            assert not writes, "Eye button submitted the login form"
                            page.get_by_test_id("login-email-input").fill(role + "@example.invalid")
                            page.get_by_test_id("login-submit-button").click()
                            expect(page.get_by_test_id("login-submit-button")).to_be_enabled()
                            assert writes == [("/api/auth/login", {"email": role + "@example.invalid", "password": synthetic_password})]
                            secure()
                            passed.append(screen + "/" + role + ": login empty/filled, keyboard, unchanged payload, no storage")

                            auth = {"token": "synthetic", "user": {"id": role, "role": role, "name": "Synthetic", "customer_id": "a"}}
                            page.evaluate("auth => sessionStorage.setItem('xras_auth', JSON.stringify(auth))", auth)
                            if role == "xras":
                                page.goto(origin + "/musteriler")
                                page.get_by_test_id("add-manager-button").click()
                                creation = "manager-form-dialog-field-password"
                                hidden(creation)
                                page.get_by_test_id(creation).fill(synthetic_password)
                                toggle(creation).click(); visible(creation)
                                expect(page.get_by_test_id(creation)).to_have_attribute("autocomplete", "new-password")
                                page.get_by_test_id("manager-form-dialog-cancel").click()
                                page.get_by_test_id("add-manager-button").click(); hidden(creation)
                                page.get_by_test_id("manager-form-dialog-cancel").click()
                                passed.append(screen + ": account creation and reopen hidden")

                                page.get_by_test_id("customer-edit-a").click()
                                page.get_by_test_id("customer-manager-password").click()
                                new, confirmation = "manager-new-password", "manager-confirm-password"
                                page.get_by_test_id("password-manager").select_option("first")
                                hidden(new); hidden(confirmation)
                                page.get_by_test_id(new).fill(synthetic_password)
                                page.get_by_test_id(confirmation).fill(synthetic_password)
                                toggle(new).click(); visible(new); hidden(confirmation)
                                toggle(confirmation).click(); visible(confirmation)
                                toggle(new).click(); hidden(new); visible(confirmation)
                                page.get_by_test_id("password-manager").select_option("second")
                                hidden(new); hidden(confirmation)
                                expect(page.get_by_test_id(new)).to_have_value("")
                                page.get_by_test_id("password-manager").select_option("first")
                                page.get_by_test_id(new).fill(synthetic_password)
                                page.get_by_test_id(confirmation).fill("Different-synthetic-password")
                                toggle(new).click(); toggle(confirmation).click()
                                page.get_by_test_id("manager-password-save").click()
                                expect(page.get_by_role("alert")).to_contain_text("Şifreler eşleşmiyor")
                                assert len(writes) == 1
                                page.get_by_test_id(confirmation).fill(synthetic_password)
                                page.get_by_test_id("manager-password-save").click()
                                expect(page.get_by_test_id("manager-password-dialog")).not_to_be_visible()
                                assert writes[-1] == ("/api/users/first", {"password": synthetic_password})
                                secure()
                                passed.append(screen + ": independent confirmation, manager switch, mismatch validation, unchanged save payload")

                            page.goto(origin + "/ayarlar")
                            page.get_by_test_id("settings-tab-security").click()
                            inputs = page.locator('input[type="password"]')
                            expect(inputs).to_have_count(3)
                            for index in range(3): expect(inputs.nth(index)).to_be_disabled()
                            eyes = page.get_by_role("button", name="Şifreyi göster", exact=True)
                            expect(eyes).to_have_count(3)
                            for index in range(3): expect(eyes.nth(index)).to_be_disabled()
                            assert not errors, errors
                            passed.append(screen + "/" + role + ": prototype fields remain disabled")
                        finally:
                            context.close()
            finally:
                browser.close()
    finally:
        server.shutdown(); server.server_close(); worker.join(3)
    print(json.dumps({"passed": len(passed), "checks": passed}, ensure_ascii=True, indent=2))


if __name__ == "__main__": main()
