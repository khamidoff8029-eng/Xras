"""Built UI with synthetic API interception only; no real users or backend."""
import json
from pathlib import Path
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect

directory = str(Path(sys.argv[1]).resolve())


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=directory, **kwargs)
    def do_GET(self):
        if not Path(self.translate_path(self.path)).is_file(): self.path = '/index.html'
        super().do_GET()
    def log_message(self, *args): pass


server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
base = 'http://127.0.0.1:%d' % server.server_port
try:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='msedge', headless=True)
        try:
            context = browser.new_context()
            context.add_init_script('sessionStorage.setItem("xras_auth",' + json.dumps(json.dumps({
                'token': 'synthetic', 'user': {'id': 'admin', 'role': 'xras', 'name': 'Synthetic Admin'}})) + ');')
            page = context.new_page()
            errors, writes = [], []
            page.on('pageerror', lambda error: errors.append(str(error)))
            state = {'empty': False, 'failure': False, 'list_failure': False}
            def route_api(route):
                request = route.request
                path = urlparse(request.url).path
                if not path.startswith('/api/'):
                    if request.url.startswith(base): route.continue_()
                    else: route.fulfill(status=200, body='')
                    return
                headers = {'Access-Control-Allow-Origin': base, 'Access-Control-Allow-Headers': 'Authorization,Content-Type',
                           'Access-Control-Allow-Methods': 'GET,PATCH,OPTIONS'}
                if request.method == 'OPTIONS':
                    route.fulfill(status=204, headers=headers); return
                if request.method == 'PATCH':
                    writes.append((path, json.loads(request.post_data)))
                    data = {'detail': 'Sentetik kayıt hatası'} if state['failure'] else {'id': 'second'}
                    route.fulfill(status=503 if state['failure'] else 200, headers=headers,
                                  content_type='application/json', body=json.dumps(data)); return
                if path == '/api/customers/a/managers' and state['list_failure']:
                    route.fulfill(status=404, headers=headers, content_type='application/json', body='{"detail":"Not Found"}')
                    return
                data = {
                    '/api/customers': [{'id': 'a', 'name': 'Customer A', 'active': True, 'branch_count': 0, 'device_count': 0}],
                    '/api/customers/a/managers': [] if state['empty'] else [
                        {'id': 'first', 'name': 'First', 'email': 'first@example.invalid', 'active': True},
                        {'id': 'second', 'name': 'Second', 'email': 'second@example.invalid', 'active': False}],
                }.get(path, [])
                route.fulfill(status=200, headers=headers, content_type='application/json', body=json.dumps(data))
            page.route('**/*', route_api)
            page.goto(base + '/musteriler')
            page.get_by_test_id('customer-edit-a').click()
            def open_password():
                page.get_by_test_id('customer-manager-password').click()
                expect(page.get_by_test_id('manager-password-dialog')).to_be_visible()
            open_password()
            expect(page.get_by_test_id('manager-password-save')).to_be_disabled()
            page.get_by_test_id('password-manager').select_option('second')
            password = page.get_by_test_id('manager-new-password')
            confirmation = page.get_by_test_id('manager-confirm-password')
            expect(password).to_have_attribute('type', 'password')
            password.fill('Synthetic-password-123')
            confirmation.fill('Different-password-123')
            page.get_by_test_id('manager-password-save').click()
            expect(page.get_by_role('alert')).to_contain_text('Şifreler eşleşmiyor')
            assert not writes
            dialog = page.get_by_test_id('manager-password-dialog')
            dialog.get_by_role('button', name='İptal', exact=True).click()
            open_password()
            expect(password).to_have_value('')
            page.get_by_test_id('password-manager').select_option('second')
            password.fill('Synthetic-password-123')
            confirmation.fill('Synthetic-password-123')
            page.get_by_test_id('manager-password-save').click()
            expect(dialog).not_to_be_visible()
            assert writes == [('/api/users/second', {'password': 'Synthetic-password-123'})]
            assert 'Synthetic-password-123' not in page.evaluate('JSON.stringify(localStorage)')
            state['failure'] = True
            open_password()
            page.get_by_test_id('password-manager').select_option('second')
            password.fill('Synthetic-password-123'); confirmation.fill('Synthetic-password-123')
            page.get_by_test_id('manager-password-save').click()
            expect(page.get_by_role('alert')).to_contain_text('Sentetik kayıt hatası')
            expect(password).to_have_value(''); expect(confirmation).to_have_value('')
            dialog.get_by_role('button', name='İptal', exact=True).click()
            state['empty'] = True
            open_password()
            expect(dialog).to_contain_text('Bu müşteriye bağlı yönetici hesabı yok')
            dialog.get_by_role('button', name='Close', exact=True).click()
            state['list_failure'] = True
            before = len(writes)
            open_password()
            expect(dialog).to_contain_text('Yönetici hesapları yüklenemedi')
            expect(page.get_by_test_id('manager-password-save')).to_have_count(0)
            assert len(writes) == before
            assert not errors, errors
            context.close()
            print('PASS manager password UI: selection, masking, mismatch, cancellation, success, failure, no-account')
        finally:
            browser.close()
finally:
    server.shutdown(); server.server_close(); thread.join(timeout=5)
