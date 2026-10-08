"""Playlist tenant regressions using mocked API; no production writes."""
import json
import os
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright


def check(browser, role="xras", customer="Customer A", switch=False, edit=False, rejected=False):
    context = browser.new_context()
    auth = {"user": {"id": "test", "name": "Test", "role": role, "customer_id": "customer-a"}, "token": "test-token"}
    context.add_init_script("localStorage.setItem('xras_auth'," + json.dumps(json.dumps(auth)) + ");")
    page = context.new_page()
    errors, writes = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    customers = [{"id": "customer-a", "name": "Customer A"}, {"id": "customer-b", "name": "Customer B"}]
    tracks = [{"id": "a", "title": "Track A", "artist": "Test", "customer_id": "customer-a"},
              {"id": "b", "title": "Track B", "artist": "Test", "customer_id": "customer-b"}]
    playlist = {"id": "playlist", "customer_id": "customer-a", "name": "Original", "track_ids": ["a"],
                "genre": "Original", "cover_hue": 30, "active": True}

    def intercept(route):
        request = route.request
        if request.method == "OPTIONS":
            route.fulfill(status=204, headers={"Access-Control-Allow-Origin": os.environ.get("XRAS_FRONTEND_TEST_URL", "http://localhost:3000"),
                "Access-Control-Allow-Headers": "Authorization, Content-Type", "Access-Control-Allow-Methods": "GET, POST, PATCH, DELETE"})
            return
        path = urlparse(request.url).path
        if path.startswith("/api/"):
            data, status = [], 200
            if request.method in ("POST", "PATCH"):
                assert request.headers.get("authorization") == "Bearer test-token"
                writes.append((request.method, path, request.post_data_json))
                status, data = (400, {"detail": "Test playlist rejected"}) if rejected else (201 if request.method == "POST" else 200, playlist)
            elif path == "/api/customers":
                assert role == "xras"
                data = customers
            elif path == "/api/tracks":
                data = tracks if role == "xras" else tracks[:1]
            elif path == "/api/playlists":
                data = [playlist] if edit else []
            route.fulfill(status=status, content_type="application/json", body=json.dumps(data),
                          headers={"Access-Control-Allow-Origin": os.environ.get("XRAS_FRONTEND_TEST_URL", "http://localhost:3000")})
        elif "emergent.sh" in request.url or "posthog" in request.url:
            route.fulfill(status=200, body="")
        else:
            route.continue_()

    page.route("**/*", intercept)
    base = os.environ.get("XRAS_FRONTEND_TEST_URL", "http://localhost:3000").rstrip("/")
    page.goto(base + "/muzik", wait_until="domcontentloaded")
    page.get_by_test_id("playlist-edit-playlist" if edit else "add-playlist-button").click()
    selector = page.get_by_test_id("playlist-form-dialog-field-customer_id")
    a, b = page.get_by_test_id("playlist-form-dialog-field-track_ids-a"), page.get_by_test_id("playlist-form-dialog-field-track_ids-b")
    if role == "xras" and not edit:
        assert a.count() == b.count() == 0
        if customer:
            selector.click()
            page.get_by_role("option", name=customer, exact=True).click()
    else:
        assert selector.count() == 0
    if customer:
        if switch:
            a.click()
            selector.click()
            page.get_by_role("option", name="Customer B", exact=True).click()
            assert a.count() == 0
            selector.click()
            page.get_by_role("option", name="Customer A", exact=True).click()
            assert a.get_attribute("aria-checked") == "false", "Previous tenant selection survived a switch"
            selector.click()
            page.get_by_role("option", name="Customer B", exact=True).click()
            customer = "Customer B"
        chosen, forbidden = (b, a) if customer == "Customer B" else (a, b)
        assert forbidden.count() == 0
        if not edit:
            chosen.click()
    page.get_by_test_id("playlist-form-dialog-field-name").fill("Test Playlist")
    page.get_by_test_id("playlist-form-dialog-field-genre").fill("Test Genre")
    page.get_by_test_id("playlist-form-dialog-field-cover_hue").fill("120")
    page.get_by_test_id("playlist-form-dialog-submit").click()
    if customer is None or rejected:
        page.get_by_text("Lütfen bir müşteri seçin." if customer is None else "Test playlist rejected", exact=True).wait_for()
        assert page.get_by_test_id("playlist-form-dialog").is_visible()
        if customer is None:
            assert not writes
    else:
        page.get_by_test_id("playlist-form-dialog").wait_for(state="hidden")
    if writes:
        expected = {"name": "Test Playlist", "genre": "Test Genre", "cover_hue": 120,
                    "track_ids": ["b" if customer == "Customer B" else "a"], "active": True}
        if role == "xras" and not edit:
            expected["customer_id"] = "customer-b" if customer == "Customer B" else "customer-a"
        assert writes == [("PATCH" if edit else "POST", "/api/playlists/playlist" if edit else "/api/playlists", expected)], writes
    assert not errors, errors
    context.close()
    print(f"PASS role={role} customer={customer} switch={switch} edit={edit} rejected={rejected}")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        try:
            check(browser)
            check(browser, customer="Customer B")
            check(browser, switch=True)
            check(browser, customer=None)
            check(browser, role="manager")
            check(browser, edit=True)
            check(browser, rejected=True)
        finally:
            browser.close()
