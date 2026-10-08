"""Check actual production CSP and blob audio with synthetic media only."""
import base64
from io import BytesIO
import os
import wave
from playwright.sync_api import sync_playwright

base = os.environ["XRAS_FRONTEND_TEST_URL"].rstrip("/")
with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    try:
        page = browser.new_page()
        page.add_init_script("window.__violations=[]; addEventListener('securitypolicyviolation', e=>window.__violations.push(e.effectiveDirective));")
        page.route("**/api/**", lambda route: route.fulfill(status=200, body="[]",
                   headers={"Content-Type": "application/json", "Access-Control-Allow-Origin": base}))
        page.goto(base + "/giris")
        page.get_by_test_id("login-submit-button").wait_for()
        assert page.evaluate("Array.from(document.scripts).every(s=>s.src && new URL(s.src).origin===location.origin)")
        assert not page.evaluate("window.__violations")
        page.evaluate("""() => {
          const inline = document.createElement('script'); inline.textContent='window.__inlineExecuted=true'; document.body.append(inline);
          const external = document.createElement('script'); external.src='https://untrusted.example.invalid/probe.js'; document.body.append(external);
        }""")
        for _ in range(40):
            if page.evaluate("window.__violations.length>=2"): break
            page.wait_for_timeout(50)
        assert page.evaluate("window.__violations.length>=2")
        assert not page.evaluate("!!window.__inlineExecuted")
        assert page.evaluate("window.__violations.every(d=>d.startsWith('script-src'))")
        output = BytesIO()
        with wave.open(output, "wb") as audio:
            audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000); audio.writeframes(b"\0\0" * 8000)
        encoded = base64.b64encode(output.getvalue()).decode()
        page.evaluate("""encoded => {
          const blob=new Blob([Uint8Array.from(atob(encoded),c=>c.charCodeAt(0))],{type:'audio/wav'});
          const audio=new Audio(URL.createObjectURL(blob)); window.__audio=audio;
          const button=document.createElement('button'); button.id='csp-audio-test'; button.textContent='Play test audio';
          button.onclick=()=>audio.play().then(()=>window.__audioPlayed=true).catch(()=>window.__audioPlayed=false);
          document.body.append(button);
        }""", encoded)
        page.locator("#csp-audio-test").click()
        for _ in range(40):
            if page.evaluate("window.__audioPlayed===true"): break
            page.wait_for_timeout(50)
        assert page.evaluate("window.__audioPlayed===true"), "Blob audio failed to play"
        assert page.evaluate("window.__violations.every(d=>d.startsWith('script-src'))")
        print("PASS production CSP: own scripts allowed, inline/untrusted scripts blocked, blob audio plays")
    finally: browser.close()
