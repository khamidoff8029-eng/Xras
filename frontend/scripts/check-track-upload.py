"""Browser upload regressions with mocked API, no production storage writes."""
import io
import json
import os
import wave
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright


def check(browser, role, status=201, select=True, with_file=True):
    context = browser.new_context()
    user = {"id": "test", "name": "Test", "role": role, "customer_id": "customer-a"}
    context.add_init_script("localStorage.setItem('xras_auth', " +
                            json.dumps(json.dumps({"user": user, "token": "test-token"})) + ");")
    context.add_init_script("window.uploadRejections = []; window.addEventListener('unhandledrejection', e => window.uploadRejections.push(String(e.reason)));")
    page = context.new_page()
    errors, requests_seen = [], []
    current_status = status
    page.on("pageerror", lambda error: errors.append(str(error)))
    customers = [{"id": "customer-a", "name": "Customer A"}, {"id": "customer-b", "name": "Customer B"}]

    def intercept(route):
        request = route.request
        path = urlparse(request.url).path
        if path.startswith("/api/"):
            code, data = 200, []
            if path == "/api/customers":
                assert role == "xras", "Manager must not request all customers"
                data = customers
            elif request.method == "POST":
                assert request.headers.get("authorization") == "Bearer test-token"
                requests_seen.append((path, request.post_data_buffer))
                code = current_status
                data = {"id": "test-track"} if code == 201 else {"detail": "Upload test rejected"}
            route.fulfill(status=code, content_type="application/json", body=json.dumps(data))
        elif "emergent.sh" in request.url or "posthog" in request.url:
            route.fulfill(status=200, body="")
        else:
            route.continue_()

    page.route("**/*", intercept)
    base = os.environ.get("XRAS_FRONTEND_TEST_URL", "http://localhost:3000").rstrip("/")
    page.goto(base + "/muzik", wait_until="domcontentloaded")
    page.get_by_test_id("add-track-button").click()
    page.get_by_test_id("track-form-dialog-field-title").fill("Test WAV")
    selector = page.get_by_test_id("track-form-dialog-field-customer_id")
    if role == "xras" and select:
        selector.click()
        page.get_by_role("option", name="Customer B", exact=True).click()
    elif role == "manager":
        assert selector.count() == 0
    if with_file:
        output = io.BytesIO()
        with wave.open(output, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(8000)
            wav.writeframes(b"\x00\x00" * 800)
        page.get_by_test_id("track-form-dialog-field-audio_file").set_input_files(
            {"name": "test.wav", "mimeType": "audio/wav", "buffer": output.getvalue()})
    page.get_by_test_id("track-form-dialog-submit").click()
    blocked = role == "xras" and not select
    if blocked or status != 201:
        page.get_by_text("Lütfen bir müşteri seçin." if blocked else "Upload test rejected", exact=True).wait_for()
        assert page.get_by_test_id("track-form-dialog").is_visible()
        assert page.get_by_test_id("track-form-dialog-submit").is_enabled()
        if blocked:
            assert not requests_seen
        else:
            # Retry preserves file/form values and closes the form after success.
            current_status = 201
            page.get_by_test_id("track-form-dialog-submit").click()
            page.get_by_test_id("track-form-dialog").wait_for(state="hidden")
            assert len(requests_seen) == 2
    else:
        page.get_by_test_id("track-form-dialog").wait_for(state="hidden")
    for path, payload in requests_seen:
        if with_file:
            assert path == "/api/tracks/upload"
            assert b'filename="test.wav"' in payload
            assert (b'name="customer_id"' in payload) == (role == "xras")
            if role == "xras":
                assert b'name="customer_id"\r\n\r\ncustomer-b\r\n' in payload
        else:
            assert path == "/api/tracks"
            assert json.loads(payload)["customer_id"] == "customer-b"
    page.wait_for_timeout(500)
    assert not errors, errors
    assert page.evaluate("window.uploadRejections") == []
    overlay = page.locator("iframe#webpack-dev-server-client-overlay")
    if overlay.is_visible():
        raise AssertionError(page.frame_locator("iframe#webpack-dev-server-client-overlay").locator("body").inner_text())
    context.close()
    print(f"PASS role={role} status={status} selected={select} file={with_file}")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("XRAS_TEST_BROWSER_CHANNEL", "msedge"), headless=True)
        try:
            check(browser, "xras")
            check(browser, "manager")
            check(browser, "xras", status=400)
            check(browser, "xras", status=500)
            check(browser, "xras", select=False)
            check(browser, "xras", with_file=False)
        finally:
            browser.close()
