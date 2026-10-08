"""Device form regression with mocked API; no real devices are created.

Run with Python + playwright installed and npm start serving localhost:3000.
"""
import json
import os
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright


def check(browser, role, selected, missing_customer=False, duplicate=False):
    branches = [
        {"id": "branch-a", "name": "Branch A", "customer_id": "customer-a"},
        {"id": "branch-b", "name": "Branch B", "customer_id": "customer-b"},
    ]
    if role == "manager":
        branches = branches[:1]
    if missing_customer:
        branches[0].pop("customer_id")
    user = {"id": "test-user", "name": "Test", "role": role, "customer_id": "customer-a"}
    context = browser.new_context()
    context.add_init_script("localStorage.setItem('xras_auth', " +
                            json.dumps(json.dumps({"user": user, "token": "test-token"})) + ");")
    page = context.new_page()
    errors, payloads = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def intercept(route):
        request = route.request
        if request.method == "OPTIONS":
            route.fulfill(status=204, headers={"Access-Control-Allow-Origin": os.environ.get("XRAS_FRONTEND_TEST_URL", "http://localhost:3000"),
                "Access-Control-Allow-Headers": "Authorization, Content-Type", "Access-Control-Allow-Methods": "GET, POST, PATCH, DELETE"})
            return
        path = urlparse(request.url).path
        if path.startswith("/api/"):
            status, data = 200, []
            if path == "/api/branches":
                data = branches
            elif path == "/api/devices" and request.method == "POST":
                assert request.headers.get("authorization") == "Bearer test-token"
                payloads.append(request.post_data_json)
                if duplicate:
                    status, data = 409, {"detail": "Bu şubeye zaten cihaz atanmış"}
                else:
                    status, data = 201, {"name": "Test Player", "api_key": "test-device-key"}
            route.fulfill(status=status, content_type="application/json", body=json.dumps(data),
                          headers={"Access-Control-Allow-Origin": os.environ.get("XRAS_FRONTEND_TEST_URL", "http://localhost:3000")})
        elif "emergent.sh" in request.url or "posthog" in request.url:
            route.fulfill(status=200, body="")
        else:
            route.continue_()

    page.route("**/*", intercept)
    base = os.environ.get("XRAS_FRONTEND_TEST_URL", "http://localhost:3000").rstrip("/")
    page.goto(base + "/cihazlar", wait_until="domcontentloaded")
    page.get_by_test_id("add-device-button").click()
    page.get_by_test_id("device-form-dialog-field-name").fill("Test Player")
    if selected:
        page.get_by_test_id("device-form-dialog-field-branch_id").click()
        if role == "manager":
            assert page.get_by_role("option", name="Branch B", exact=True).count() == 0
        page.get_by_role("option", name=selected, exact=True).click()
    page.get_by_test_id("device-form-dialog-field-volume").fill("73")
    page.get_by_test_id("device-form-dialog-field-activated").click()
    page.get_by_test_id("device-form-dialog-submit").click()
    blocked = role == "xras" and (not selected or missing_customer)
    if blocked:
        page.get_by_text("Lütfen müşterisi belirli bir şube seçin.", exact=True).wait_for()
        assert not payloads
        assert page.get_by_test_id("device-form-dialog").is_visible()
    else:
        if duplicate:
            page.get_by_text("Bu şubeye zaten cihaz atanmış", exact=True).wait_for()
            assert page.get_by_test_id("device-key-dialog").count() == 0
            assert page.get_by_test_id("device-form-dialog").is_visible()
        else:
            page.get_by_test_id("device-api-key-value").wait_for()
            assert page.get_by_test_id("device-api-key-value").inner_text() == "test-device-key"
        expected = {"name": "Test Player", "branch_id": "branch-b" if selected == "Branch B" else "branch-a",
                    "volume": 73, "activated": True}
        if role == "xras":
            expected["customer_id"] = "customer-b" if selected == "Branch B" else "customer-a"
        assert payloads == [expected], payloads
    assert not errors, errors
    context.close()
    print(f"PASS role={role} branch={selected} missing_customer={missing_customer} duplicate={duplicate}")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("XRAS_TEST_BROWSER_CHANNEL", "msedge"), headless=True)
        try:
            check(browser, "xras", "Branch A")
            check(browser, "xras", "Branch B")
            check(browser, "manager", "Branch A")
            check(browser, "xras", None)
            check(browser, "xras", "Branch A", missing_customer=True)
            check(browser, "xras", "Branch A", duplicate=True)
        finally:
            browser.close()
