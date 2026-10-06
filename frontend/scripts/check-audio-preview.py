"""Preview regression with real browser audio playback and mocked tenant API.

Requires Playwright/Edge and a running frontend (XRAS_FRONTEND_TEST_URL).
No backend/storage writes; audio is a generated WAV served by the test.
"""
import io
import json
import os
import wave
from urllib.parse import urlparse

from playwright.sync_api import Error, sync_playwright


def check(browser, role):
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(b"\x00\x00" * 8000 * 12)
    audio_bytes = output.getvalue()
    context = browser.new_context()
    user = {"id": "test", "name": "Test", "role": role, "customer_id": "customer"}
    context.add_init_script("localStorage.setItem('xras_auth', " +
                            json.dumps(json.dumps({"user": user, "token": "test-token"})) + ");")
    context.add_init_script("""
        window.previewAudios = [];
        window.previewBlobs = new Set();
        const NativeAudio = window.Audio;
        window.Audio = function(src) {
            const audio = new NativeAudio(src);
            const play = audio.play.bind(audio);
            audio.play = function() {
                window.previewPlayActivation = navigator.userActivation.isActive;
                if (window.previewBlockNextPlay) {
                    window.previewBlockNextPlay = false;
                    return Promise.reject(new DOMException('Test Safari gesture restriction', 'NotAllowedError'));
                }
                return play();
            };
            window.previewAudios.push(audio);
            return audio;
        };
        const create = URL.createObjectURL.bind(URL);
        const revoke = URL.revokeObjectURL.bind(URL);
        URL.createObjectURL = blob => { const url = create(blob); window.previewBlobs.add(url); return url; };
        URL.revokeObjectURL = url => { window.previewBlobs.delete(url); revoke(url); };
        window.previewRejections = [];
        window.addEventListener('unhandledrejection', e => window.previewRejections.push(String(e.reason)));
    """)
    page = context.new_page()
    errors, held = [], []
    mode = "normal"
    page.on("pageerror", lambda error: errors.append(str(error)))

    def respond_audio(route):
        try:
            route.fulfill(status=200, content_type="audio/wav", body=audio_bytes)
        except Error:
            pass  # The request may already be canceled by stop/unmount.

    def intercept(route):
        nonlocal mode
        path = urlparse(route.request.url).path
        if path.startswith("/api/"):
            assert route.request.headers.get("authorization") == "Bearer test-token"
            if path.startswith("/api/audio/track/"):
                if mode == "hold" and path.endswith("/a"):
                    held.append(route)
                elif mode == "fail":
                    route.fulfill(status=503, content_type="application/json", body='{"detail":"Test error"}')
                else:
                    respond_audio(route)
            else:
                data = []
                if path == "/api/tracks":
                    data = [{"id": tid, "title": tid, "artist": "Test", "duration": "0:12", "has_file": True}
                            for tid in ("a", "b")]
                route.fulfill(status=200, content_type="application/json", body=json.dumps(data))
        elif "emergent.sh" in route.request.url or "posthog" in route.request.url:
            route.fulfill(status=200, body="")
        else:
            route.continue_()

    page.route("**/*", intercept)
    base = os.environ.get("XRAS_FRONTEND_TEST_URL", "http://localhost:3000").rstrip("/")
    page.goto(base + "/muzik", wait_until="domcontentloaded")
    a, b = page.get_by_test_id("track-preview-a"), page.get_by_test_id("track-preview-b")

    def label(button, text):
        button.get_by_text(text, exact=True).wait_for()

    def clean():
        assert page.evaluate("previewAudios.every(a => a.paused && !a.getAttribute('src'))")
        assert page.evaluate("previewBlobs.size") == 0

    a.click()
    label(a, "Durdur")
    assert page.evaluate("previewAudios.length === 1 && !previewAudios[0].paused")
    a.click()
    label(a, "Önizle")
    clean()
    a.click()
    label(a, "Durdur")
    assert page.evaluate("previewAudios.length === 2 && previewAudios[1].currentTime < 2")
    b.click()
    label(b, "Durdur")
    label(a, "Önizle")
    assert page.evaluate("previewAudios[1].paused && previewAudios.filter(a => !a.paused).length === 1")
    page.evaluate("previewAudios.at(-1).currentTime = previewAudios.at(-1).duration - 0.05")
    label(b, "Önizle")
    clean()

    mode = "hold"
    a.click()
    page.wait_for_timeout(150)
    assert held
    before = page.evaluate("previewAudios.length")
    a.click()  # Cancel while the download is pending.
    respond_audio(held.pop())
    page.wait_for_timeout(150)
    assert page.evaluate("previewAudios.length") == before
    clean()
    a.click()
    page.wait_for_timeout(150)
    assert held
    b.click()  # A late response from A must never start after B.
    label(b, "Durdur")
    respond_audio(held.pop())
    page.wait_for_timeout(150)
    assert page.evaluate("previewAudios.filter(a => !a.paused).length") == 1
    label(a, "Önizle")
    page.get_by_test_id("nav-devices").first.click()
    page.get_by_test_id("add-device-button").wait_for()
    clean()

    page.get_by_test_id("nav-music").first.click()
    a = page.get_by_test_id("track-preview-a")
    mode = "fail"
    a.click()
    page.get_by_text("Ses dosyası yüklenemedi", exact=True).wait_for()
    label(a, "Önizle")
    clean()
    # Safari policy rejection retains the downloaded blob for a direct click retry.
    mode = "normal"
    page.evaluate("window.previewBlockNextPlay = true")
    a.click()
    page.get_by_text("Ses hazır. Oynatmak için Önizle'ye tekrar dokunun.", exact=True).wait_for()
    label(a, "Önizle")
    assert page.evaluate("previewBlobs.size") == 1
    count = page.evaluate("previewAudios.length")
    a.click()
    label(a, "Durdur")
    assert page.evaluate("previewPlayActivation") is True
    assert page.evaluate("previewAudios.length") == count
    a.click()
    clean()
    mode = "hold"
    a.click()
    page.wait_for_timeout(150)
    assert held
    page.get_by_test_id("nav-devices").first.click()
    page.get_by_test_id("add-device-button").wait_for()
    respond_audio(held.pop())
    page.wait_for_timeout(150)
    clean()
    assert not errors, errors
    assert page.evaluate("previewRejections") == []
    context.close()
    print(f"PASS {role}: play, stop, restart, switch, natural end, cancel download, late response, unmount, failed download, Safari permission retry")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("XRAS_TEST_BROWSER_CHANNEL", "msedge"),
                                             headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        try:
            for role in ("xras", "manager"):
                check(browser, role)
        finally:
            browser.close()
