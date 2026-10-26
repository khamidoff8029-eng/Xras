"""Synthetic 1,001-device browser load regression; no live network/database."""
import json
from pathlib import Path
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from playwright.sync_api import sync_playwright, expect

directory = str(Path(sys.argv[1]).resolve())


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=directory, **kwargs)
    def do_GET(self):
        if not Path(self.translate_path(self.path)).is_file():
            self.path = "/index.html"
        super().do_GET()
    def log_message(self, *args):
        pass


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
worker = threading.Thread(target=server.serve_forever, daemon=True)
worker.start()
base = "http://127.0.0.1:" + str(server.server_port)
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        try:
            for role in ("xras", "manager"):
                context = browser.new_context()
                auth = {"token": "synthetic", "user": {"id": "test", "role": role, "name": "Test", "customer_id": "a"}}
                context.add_init_script('sessionStorage.setItem("xras_auth",' + json.dumps(json.dumps(auth)) + ');')
                page = context.new_page()
                page.clock.install()
                state = {"offline": False, "full_reads": 0, "telemetry": [], "full_bytes": 0, "telemetry_bytes": 0}
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                devices = [{"id": "fleet-%04d" % i, "customer_id": "a", "name": "Fleet Device %04d" % i,
                            "activated": True, "status": "online", "volume": 50, "branch_name": "Synthetic branch",
                            "current_playlist": "Synthetic playlist", "last_seen": "2026-10-10T12:00:00+00:00"} for i in range(1001)]
                by_id = {d["id"]: d for d in devices}

                def route_api(route):
                    req = route.request
                    url = urlparse(req.url)
                    if not url.path.startswith("/api/"):
                        if req.url.startswith(base): route.continue_()
                        else: route.fulfill(status=200, body="")
                        return
                    headers = {"Access-Control-Allow-Origin": base, "Access-Control-Allow-Headers": "Authorization,Content-Type",
                               "Access-Control-Allow-Methods": "GET,POST,OPTIONS", "Access-Control-Expose-Headers": "X-Has-More,X-Next-Offset"}
                    if req.method == "OPTIONS":
                        route.fulfill(status=204, headers=headers)
                        return
                    if url.path == "/api/devices":
                        query = parse_qs(url.query)
                        offset = int(query.get("offset", [0])[0])
                        limit = int(query.get("limit", [500])[0])
                        data = devices[offset:offset + limit]
                        state["full_reads"] += 1
                        headers.update({"X-Has-More": str(offset + len(data) < len(devices)).lower(),
                                        "X-Next-Offset": str(offset + len(data))})
                        state["full_bytes"] += len(json.dumps(data).encode())
                    elif url.path == "/api/operations/device-telemetry":
                        assert req.method == "POST"
                        ids = json.loads(req.post_data)["device_ids"]
                        assert 1 <= len(ids) <= 500 and all(d in by_id for d in ids)
                        state["telemetry"].append(ids)
                        data = [{"id": d, "customer_id": "a", "volume": 50, "status": "offline" if state["offline"] else "online"} for d in ids]
                        state["telemetry_bytes"] += len(json.dumps(data).encode())
                    else:
                        assert req.method == "GET", "Unexpected business write"
                        data = []
                    route.fulfill(status=200, headers=headers, content_type="application/json", body=json.dumps(data))

                page.route("**/*", route_api)
                try:
                    page.goto(base + "/cihazlar")
                    expect(page.get_by_test_id("device-row-fleet-1000")).to_be_visible(timeout=15000)
                    assert state["full_reads"] == 3
                    initial_bytes = state["full_bytes"]
                    for cycle in range(4):
                        state["offline"] = cycle % 2 == 0
                        page.clock.fast_forward(11000)
                        expect(page.get_by_test_id("device-row-fleet-0000")).to_contain_text("Çevrimdışı" if state["offline"] else "Çevrimiçi")
                        assert state["full_reads"] == 3
                        assert len(state["telemetry"]) == (cycle + 1) * 3
                    assert state["telemetry_bytes"] < initial_bytes * 4
                    devices[0]["name"] = "Refreshed Fleet Device"
                    page.evaluate("Object.defineProperty(document, 'hidden', {configurable: true, value: true})")
                    # This intentionally hidden document has no accessible role
                    # tree in current Edge. Trigger the queued refresh directly;
                    # real visible user clicks are covered by the music tests.
                    page.get_by_test_id("sync-devices-button").dispatch_event("click")
                    assert state["full_reads"] == 3
                    page.evaluate("Object.defineProperty(document, 'hidden', {configurable: true, value: false}); document.dispatchEvent(new Event('visibilitychange'))")
                    try:
                        expect(page.get_by_test_id("device-row-fleet-0000")).to_contain_text("Refreshed Fleet Device")
                    except AssertionError:
                        print("Fleet refresh diagnostics:", role, "full_reads=", state["full_reads"],
                              "telemetry_batches=", len(state["telemetry"]),
                              "hidden=", page.evaluate("document.hidden"),
                              "connection_errors=", page.get_by_test_id("devices-connection-error").all_text_contents(), flush=True)
                        raise
                    # Wait for the final full page, not merely a retained row.
                    page.wait_for_function("() => !document.querySelector('[data-testid=devices-connection-error]')")
                    expect(page.get_by_test_id("device-row-fleet-1000")).to_be_visible()
                    assert state["full_reads"] == 6
                    assert not errors, errors
                    print("PASS synthetic fleet:", role, "1001 devices; 4 telemetry cycles; manual full refresh; payload smaller", flush=True)
                finally:
                    context.close()
        finally:
            browser.close()
finally:
    server.shutdown()
    server.server_close()
    worker.join(3)
