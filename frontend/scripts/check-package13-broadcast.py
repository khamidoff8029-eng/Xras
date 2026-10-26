"""Committed-but-lost response, reload and deliberate next publication; synthetic API only."""
import importlib.util
import json
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import expect

spec = importlib.util.spec_from_file_location('browser_base', Path(__file__).with_name('check-package6-browser.py'))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)


def scenario(browser, origin, role, kind):
    if kind != 'broadcast': return
    context = browser.new_context()
    context.add_init_script("sessionStorage.setItem('xras_auth'," + json.dumps(json.dumps({
        'token': 'synthetic', 'user': {'id': 'test', 'role': role, 'name': 'Test', 'customer_id': 'a'}})) + ');')
    page = context.new_page()
    errors, writes, logical = [], [], {}
    page.on('pageerror', lambda error: errors.append(str(error)))

    def intercept(route):
        request, path = route.request, urlparse(route.request.url).path
        if not path.startswith('/api/'):
            if request.url.startswith(origin): route.continue_()
            else: route.fulfill(status=200, body='')
            return
        headers = {'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Headers': 'Authorization,Content-Type'}
        if request.method == 'OPTIONS':
            route.fulfill(status=204, headers=headers)
            return
        status = 200
        if request.method == 'POST':
            assert path == '/api/announcements/ann/broadcast'
            identity = request.post_data_json['request_id']
            writes.append(identity)
            logical.setdefault(('a', identity), {'queued': True, 'broadcast_id': identity})
            data = logical[('a', identity)]
            if len(writes) == 1: status, data = 504, {'detail': 'Synthetic lost response after commit'}
        else:
            data = {'/api/announcements': [{'id': 'ann', 'customer_id': 'a', 'name': 'Test', 'active': True, 'has_file': True}],
                    '/api/customers': [{'id': 'a', 'name': 'Tenant A'}]}.get(path, [])
        route.fulfill(status=status, content_type='application/json', body=json.dumps(data), headers=headers)

    page.route('**/*', intercept)
    try:
        page.goto(origin + '/anonslar')
        button = page.get_by_test_id('broadcast-announcement-ann')
        button.click()
        page.get_by_text('Synthetic lost response after commit', exact=True).wait_for()
        page.reload()
        button.wait_for()
        assert len(writes) == 1  # Reload never sends automatically.
        button.click()
        expect(button).to_be_enabled()
        page.get_by_text('Anons hedef cihazlar için sıraya alındı. Çevrimdışı cihazlar 5 dakika içinde bağlanmalı.', exact=True).wait_for()
        assert writes[0] == writes[1] and len(logical) == 1
        button.click()  # Acknowledged first publication; user deliberately requests another.
        expect(button).to_be_enabled()
        page.wait_for_function("old => Object.keys(localStorage).filter(k => k.startsWith('xras_broadcast_request:')).some(k => { const r = JSON.parse(localStorage.getItem(k)); return r.state === 'confirmed' && r.id !== old; })", arg=writes[0])
        assert len(writes) == 3 and writes[2] != writes[0] and len(logical) == 2
        assert not errors, errors
        print('PASS reload/lost response/no automatic send/explicit next publication:', role, flush=True)
    finally:
        context.close()


base.scenario = scenario
if __name__ == '__main__': base.main()
