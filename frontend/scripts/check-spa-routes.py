"""Test the configured Render rewrites against the production frontend build."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
import threading
from urllib.request import urlopen
from urllib.error import HTTPError

from playwright.sync_api import sync_playwright

FRONTEND = Path(__file__).resolve().parents[1]
ROOT = FRONTEND.parent
config = json.loads(subprocess.check_output([
    "node", "-e", "const fs=require('fs'),yaml=require('js-yaml');process.stdout.write(JSON.stringify(yaml.load(fs.readFileSync('../render.yaml','utf8'))));"
], cwd=FRONTEND, text=True))
service = config["services"][0]
assert service["runtime"] == "static" and service["rootDir"] == "frontend"
rewrites = {route["source"]: route["destination"] for route in service["routes"] if route["type"] == "rewrite"}
pages = set(re.findall(r'<Route path="([^"*]+)"', (FRONTEND / "src/App.js").read_text(encoding="utf-8"))) - {"/"}
assert pages == set(rewrites), (pages, rewrites)
assert set(rewrites.values()) == {"/index.html"}
BUILD = FRONTEND / service["staticPublishPath"]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BUILD), **kwargs)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if not Path(self.translate_path(path)).is_file() and path in rewrites:
            self.path = rewrites[path]
        super().do_GET()

    def log_message(self, *args):
        pass


def check(base):
    index = (BUILD / "index.html").read_bytes()
    for route in sorted(pages | {"/"}):
        with urlopen(base + route) as response:
            assert response.status == 200
            assert response.read() == index
    for route in ("/api/nonexistent", "/static/js/nonexistent.js"):
        try:
            urlopen(base + route)
            raise AssertionError("Missing API/asset was rewritten: " + route)
        except HTTPError as error:
            assert error.code == 404
            error.close()
    asset = next((BUILD / "static/js").glob("main.*.js"))
    with urlopen(base + "/" + asset.relative_to(BUILD).as_posix()) as response:
        assert response.status == 200 and response.read() == asset.read_bytes()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        try:
            for role in ("xras", "manager"):
                context = browser.new_context()
                auth = {"user": {"id": "test", "role": role, "name": "Test", "customer_id": "customer"}, "token": "test-token"}
                context.add_init_script("localStorage.setItem('xras_auth'," + json.dumps(json.dumps(auth)) + ");")
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))

                def mock(route):
                    if "/api/" in route.request.url:
                        data = {} if "dashboard/summary" in route.request.url else []
                        route.fulfill(status=200, content_type="application/json", body=json.dumps(data))
                    elif "emergent.sh" in route.request.url or "posthog" in route.request.url:
                        route.fulfill(status=200, body="")
                    else:
                        route.continue_()

                page.route("**/*", mock)
                for path, testid in (("/muzik", "add-track-button"), ("/cihazlar", "add-device-button")):
                    assert page.goto(base + path).status == 200
                    page.get_by_test_id(testid).wait_for()
                    assert page.reload().status == 200
                    page.get_by_test_id(testid).wait_for()
                page.goto(base + "/musteriler")
                if role == "manager":
                    page.wait_for_url(base + "/")
                page.get_by_test_id("logout-button").first.click()
                page.get_by_test_id("login-submit-button").wait_for()
                assert page.reload().status == 200
                page.get_by_test_id("login-submit-button").wait_for()
                assert not errors, errors
                context.close()
                print(f"PASS {role}: direct routes, refresh, role guard, logout refresh")
        finally:
            browser.close()
    print("PASS Render config: all SPA routes, existing asset, API/asset 404 separation")


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        check(f"http://127.0.0.1:{server.server_port}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
