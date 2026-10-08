"""Browser login regression, using test responses and a fresh profile per case.

Run with Python + playwright installed while npm start serves localhost:3000.
No real credentials are used. Third-party analytics POSTs are intercepted.
"""
import json
import os
from playwright.sync_api import sync_playwright


def check(browser, role, external_scripts, rejected=False):
    context = browser.new_context()
    page = context.new_page()
    errors = []
    authorized_headers = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    user = {"id": "runtime-test", "name": "Runtime Test", "email": "runtime@example.com",
            "role": role, "customer_id": "test-customer" if role == "manager" else None, "active": True}

    def intercept(route):
        url = route.request.url
        if route.request.method == "OPTIONS":
            route.fulfill(status=204, headers={"Access-Control-Allow-Origin": os.environ.get("XRAS_FRONTEND_TEST_URL", "http://localhost:3000"),
                "Access-Control-Allow-Headers": "Authorization, Content-Type", "Access-Control-Allow-Methods": "GET, POST, PATCH, DELETE"})
            return
        if "/api/" in url:
            if url.endswith("/auth/login"):
                data = {"detail": "Test login rejected"} if rejected else {"access_token": "runtime-test-token", "user": user}
                status = 401 if rejected else 200
            else:
                authorized_headers.append(route.request.headers.get("authorization"))
                status = 200
                data = {} if "/dashboard/summary" in url else []
            route.fulfill(status=status, content_type="application/json", body=json.dumps(data),
                          headers={"Access-Control-Allow-Origin": os.environ.get("XRAS_FRONTEND_TEST_URL", "http://localhost:3000")})
        elif "emergent.sh" in url or "posthog" in url:
            if not external_scripts:
                route.fulfill(status=200, content_type="application/javascript", body="")
            elif route.request.method == "POST":
                route.fulfill(status=200, body="{}")
            else:
                route.continue_()
        else:
            route.continue_()

    page.route("**/*", intercept)
    base = os.environ.get("XRAS_FRONTEND_TEST_URL", "http://localhost:3000").rstrip("/")
    page.goto(base + "/giris", wait_until="domcontentloaded")
    page.get_by_test_id("login-email-input").fill("runtime@example.com")
    page.get_by_test_id("login-password-input").fill("test-only-password")
    page.get_by_test_id("login-submit-button").click()
    if rejected:
        page.get_by_text("Test login rejected", exact=True).wait_for()
        assert page.url.endswith("/giris")
        assert page.evaluate("localStorage.getItem('xras_auth') === null")
    else:
        page.get_by_test_id("sidebar-navigation").first.wait_for()
        assert page.url == base + "/"
        assert page.evaluate("JSON.parse(localStorage.getItem('xras_auth')).token") == "runtime-test-token"
        assert (page.get_by_test_id("nav-customers").count() > 0) == (role == "xras")
        page.reload(wait_until="domcontentloaded")
        page.get_by_test_id("sidebar-navigation").first.wait_for()
        page.get_by_test_id("logout-button").first.click()
        page.get_by_test_id("login-submit-button").wait_for()
        assert page.evaluate("localStorage.getItem('xras_auth') === null")
        assert authorized_headers and all(header == "Bearer runtime-test-token" for header in authorized_headers)
    page.wait_for_timeout(1500)
    native_descriptor = page.evaluate("Function.prototype.toString.call(Object.getOwnPropertyDescriptor).includes('[native code]')")
    assert native_descriptor, "A loaded script replaced Object.getOwnPropertyDescriptor"
    assert not errors, errors
    print(json.dumps({"role": role, "external_scripts": external_scripts, "rejected": rejected,
                      "result": "passed", "page_errors": 0, "native_descriptor": native_descriptor}))
    context.close()


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("XRAS_TEST_BROWSER_CHANNEL", "msedge"), headless=True)
        try:
            for external in (True, False):
                for role in ("xras", "manager"):
                    check(browser, role, external)
            check(browser, "xras", True, rejected=True)
        finally:
            browser.close()
