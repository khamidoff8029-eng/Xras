"""Local built frontend with synthetic API; never contacts a production service."""
import json
import sys
import threading
from collections import Counter
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect

directory = str(Path(sys.argv[1]).resolve())

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=directory, **kwargs)
    def do_GET(self):
        if not Path(self.translate_path(self.path)).is_file():
            self.path = '/index.html'
        super().do_GET()
    def log_message(self, *args):
        pass

server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
worker = threading.Thread(target=server.serve_forever, daemon=True)
worker.start()
base = 'http://127.0.0.1:' + str(server.server_port)
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        try:
            for role in ('xras', 'manager'):
                context = browser.new_context()
                auth = {'token': 'synthetic-test-token', 'user': {'id': 'test', 'name': 'Test', 'role': role, 'customer_id': 'a'}}
                context.add_init_script('localStorage.setItem("xras_auth",' + json.dumps(json.dumps(auth)) + ');')
                page = context.new_page()
                reads, errors = Counter(), []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.on('requestfailed', lambda r: errors.append(r.failure))
                page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
                def intercept(route):
                    req = route.request
                    path = urlparse(req.url).path
                    if not path.startswith('/api/'):
                        if req.url.startswith(base): route.continue_()
                        else: route.fulfill(status=200, body='')
                        return
                    headers = {'Access-Control-Allow-Origin': base, 'Access-Control-Allow-Headers': 'Authorization, Content-Type',
                               'Access-Control-Allow-Methods': 'GET, OPTIONS'}
                    if req.method == 'OPTIONS':
                        route.fulfill(status=204, headers=headers)
                        return
                    assert req.method == 'GET', 'Navigation test must not write'
                    reads[path] += 1
                    data = {
                        '/api/customers': [{'id': 'a', 'name': 'Alpha', 'active': True}, {'id': 'b', 'name': 'Beta', 'active': False}],
                        '/api/branches': [{'id': 'branch', 'name': 'Branch Alpha', 'customer_id': 'a', 'active': True}],
                        '/api/playlists': [{'id': 'playlist', 'name': 'Playlist Alpha', 'customer_id': 'a', 'track_ids': [], 'active': True}],
                        '/api/tracks': [],
                    }.get(path, [])
                    route.fulfill(status=200, content_type='application/json', body=json.dumps(data), headers=headers)
                page.route('**/*', intercept)
                page.goto(base + ('/musteriler' if role == 'xras' else '/subeler'))
                try:
                    if role == 'xras':
                        expect(page.get_by_test_id('customer-row-a')).to_be_visible()
                        page.get_by_test_id('customers-search-input').fill('beta')
                        expect(page.get_by_test_id('customer-row-a')).to_have_count(0)
                        expect(page.get_by_test_id('customer-row-b')).to_be_visible()
                        page.locator('a[href="/subeler"]').first.click()
                    expect(page.get_by_test_id('branch-card-branch')).to_be_visible()
                    page.get_by_test_id('branches-search-input').fill('missing')
                    expect(page.get_by_test_id('branch-card-branch')).to_have_count(0)
                    page.locator('a[href="/muzik"]').first.click()
                    expect(page.get_by_test_id('playlist-card-playlist')).to_be_visible()
                    page.get_by_test_id('playlists-search-input').fill('missing')
                    expect(page.get_by_test_id('playlist-card-playlist')).to_have_count(0)
                    assert reads['/api/customers'] == (1 if role == 'xras' else 0), dict(reads)
                    assert not errors, errors
                    print('PASS Package 10 browser:', role, dict(reads), flush=True)
                except Exception:
                    print('Browser diagnostics:', dict(reads), errors, flush=True)
                    raise
                finally:
                    context.close()
                context = browser.new_context()
                page = context.new_page()
                login_errors = []
                page.on('pageerror', lambda e: login_errors.append(str(e)))
                def login_api(route):
                    req = route.request
                    path = urlparse(req.url).path
                    if not path.startswith('/api/'):
                        if req.url.startswith(base): route.continue_()
                        else: route.fulfill(status=200, body='')
                        return
                    headers = {'Access-Control-Allow-Origin': base, 'Access-Control-Allow-Headers': 'Authorization, Content-Type',
                               'Access-Control-Allow-Methods': 'GET, POST, OPTIONS'}
                    if req.method == 'OPTIONS':
                        route.fulfill(status=204, headers=headers)
                        return
                    if path == '/api/auth/login':
                        data = {'access_token': auth['token'], 'user': auth['user']}
                    else:
                        assert req.method == 'GET'
                        assert req.headers.get('authorization') == 'Bearer ' + auth['token']
                        data = {} if path == '/api/dashboard/summary' else []
                    route.fulfill(status=200, content_type='application/json', body=json.dumps(data), headers=headers)
                page.route('**/*', login_api)
                try:
                    page.goto(base + '/giris')
                    page.get_by_test_id('login-email-input').fill('synthetic@example.invalid')
                    page.get_by_test_id('login-password-input').fill('synthetic-test-only')
                    page.get_by_test_id('login-submit-button').click()
                    expect(page.get_by_test_id('sidebar-navigation').first).to_be_visible()
                    page.reload()
                    expect(page.get_by_test_id('sidebar-navigation').first).to_be_visible()
                    page.get_by_test_id('logout-button').first.click()
                    expect(page.get_by_test_id('login-submit-button')).to_be_visible()
                    assert page.evaluate('localStorage.getItem("xras_auth")') is None
                    assert not login_errors, login_errors
                    print('PASS Package 10 login/reload/logout:', role, flush=True)
                finally:
                    context.close()
        finally:
            browser.close()
finally:
    server.shutdown()
    server.server_close()
    worker.join(3)
