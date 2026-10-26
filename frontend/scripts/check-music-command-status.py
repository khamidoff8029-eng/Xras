"""Local built UI, fake clock and synthetic APIs; never uses live accounts."""
import argparse
import copy
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright, expect


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('build', type=Path)
    parser.add_argument('--baseline', action='store_true')
    args = parser.parse_args()
    directory = args.build.resolve()
    assert (directory / 'index.html').is_file()
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw): super().__init__(*a, directory=str(directory), **kw)
        def do_GET(self):
            if not Path(self.translate_path(self.path)).is_file(): self.path = '/index.html'
            super().do_GET()
        def log_message(self, *a): pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    origin = 'http://127.0.0.1:%d' % server.server_port
    results = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='msedge', headless=True)
            try:
                for role in ('xras', 'manager'):
                    kinds = ('latency',) if args.baseline else ('latency', 'failed', 'offline', 'superseded', 'network', 'expiry', 'hidden', 'unmount', 'double', 'play', 'volume', 'batch', 'stale', 'dispatched', 'denied', 'session', 'slow', 'old-command', 'reject')
                    for kind in kinds:
                        print('CASE', role, kind, flush=True)
                        context = browser.new_context()
                        auth = {'token': 'synthetic-' + role, 'user': {'id': role, 'role': role, 'customer_id': 'own', 'name': 'Test'}}
                        context.add_init_script('sessionStorage.setItem("xras_auth",' + json.dumps(json.dumps(auth)) + ');')
                        page = context.new_page()
                        page.clock.install(time=datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc))
                        page.clock.pause_at(datetime(2026, 10, 25, 12, 0, 1, tzinfo=timezone.utc))
                        errors, writes, reads = [], [], []
                        page.on('pageerror', lambda error: errors.append(str(error)))
                        device = {'id': 'own-device', 'customer_id': 'own', 'name': 'Device A', 'activated': True,
                            'status': 'online', 'music_control_version': 1, 'playback_state': 'playing',
                            'current_track_title': 'Track', 'reported_volume': 50, 'volume': 50, 'music_command': None}
                        second = {**device, 'id': 'second-device', 'name': 'Device B'}
                        if kind == 'reject': device['music_command'] = {'id':'0'*32,'action':'pause','status':'applied','expires_at':'2099-01-01T00:00:00+00:00'}
                        state = {'phase': 'applied' if kind == 'reject' else 'pending', 'reject': False, 'status_errors': False, 'full': 0, 'hold': None}

                        def route_api(route):
                            request, path = route.request, urlparse(route.request.url).path
                            if not path.startswith('/api/'):
                                if request.url.startswith(origin): route.continue_()
                                else: route.fulfill(status=200, body='')
                                return
                            headers = {'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Headers': 'Authorization,Content-Type',
                                'Access-Control-Allow-Methods': 'GET,POST,OPTIONS'}
                            def respond(data, status=200): route.fulfill(status=status, headers=headers, content_type='application/json', body=json.dumps(data))
                            if request.method == 'OPTIONS': respond({}, 204); return
                            assert request.headers.get('authorization') == 'Bearer synthetic-' + role
                            if path.endswith('/music'):
                                assert request.method == 'POST'
                                body = request.post_data_json
                                writes.append((path, body))
                                if kind == 'reject': respond({'detail':'Synthetic command rejected'},409); return
                                target = second if 'second-device' in path else device
                                command = {'id': format(len(writes), '032x'), **body,
                                    'status': 'pending', 'expires_at': '2099-01-01T00:00:00+00:00'}
                                target['music_command'] = command
                                if kind == 'double': state['hold'] = (route, copy.deepcopy(command), headers)
                                else: respond(command)
                            elif path == '/api/devices':
                                state['full'] += 1
                                row = copy.deepcopy(device)
                                if row['music_command']: row['music_command']['status'] = state['phase']
                                if state.get('hold_full'):
                                    row['music_command']['status'] = 'pending'
                                    state['old_full'] = (route, row, headers)
                                    return
                                respond([row, copy.deepcopy(second)] if kind == 'batch' else [row])
                            elif path == '/api/operations/device-telemetry':
                                ids = request.post_data_json['device_ids']
                                reads.append(ids)
                                assert set(ids) <= {'own-device', 'second-device'}
                                if state['status_errors']: respond({'detail': 'synthetic unavailable'}, 503); return
                                if kind == 'denied': respond({'detail': 'synthetic forbidden'}, 403); return
                                rows = []
                                for target in (device, second):
                                    if target['id'] not in ids: continue
                                    row = copy.deepcopy(target)
                                    if row['music_command']:
                                        row['music_command']['status'] = state['phase']
                                        if kind == 'superseded': row['music_command']['id'] = 'c' * 32
                                    if kind == 'offline': row['status'] = 'offline'
                                    rows.append(row)
                                if kind == 'slow': state['held_status'] = (route, rows, headers)
                                else: respond(rows)
                            else:
                                assert request.method == 'GET', path
                                respond([])

                        page.route('**/*', route_api)
                        try:
                            page.goto(origin + '/cihazlar')
                            control = page.get_by_label('Device A müzik kontrolü', exact=True)
                            expect(control).to_be_visible()
                            action = 'play' if kind == 'play' else 'volume' if kind == 'volume' else 'pause'
                            if kind == 'volume': control.get_by_label('Müzik ses seviyesi').fill('72')
                            label = {'play': 'Çal', 'pause': 'Duraklat', 'volume': 'Ses 72%'}[action]
                            button = control.get_by_role('button', name=label, exact=True)
                            button.click()
                            if kind == 'reject':
                                expect(control.get_by_role('alert')).to_contain_text('Synthetic command rejected')
                                expect(control.get_by_role('status')).to_contain_text('Komut kabulü doğrulanamadı')
                                expect(control.get_by_test_id('music-confirmation-own-device')).to_have_count(0)
                                page.clock.fast_forward(3000)
                                assert len(writes)==1 and not reads
                                results.append({'role':role,'case':kind,'passed':True})
                                continue
                            if kind == 'double':
                                expect(control).to_contain_text('Komut gönderiliyor')
                                button.dispatch_event('click')
                                assert len(writes) == 1
                                route, command, headers = state['hold']
                                route.fulfill(status=200, headers=headers, content_type='application/json', body=json.dumps(command))
                            expect(control).to_contain_text('Komut bekliyor')
                            expect(control.get_by_role('button', name='Sonraki', exact=True)).to_be_disabled()
                            assert 'Uygulandı' not in control.inner_text(), 'POST acceptance is not a Player ACK'
                            if kind == 'batch':
                                page.get_by_label('Device B müzik kontrolü', exact=True).get_by_role('button', name='Duraklat', exact=True).click()
                                expect(page.get_by_label('Device B müzik kontrolü', exact=True)).to_contain_text('Komut bekliyor')
                            # Settle React effects before choosing the synthetic ACK
                            # instant; jumping the clock while a subscription is
                            # mounting would add a fictitious extra polling tick.
                            page.clock.run_for(100)
                            if kind == 'session':
                                page.evaluate('sessionStorage.removeItem("xras_auth")')
                                page.clock.fast_forward(2000)
                                time.sleep(.05); page.evaluate('0')
                                assert not reads, reads
                                assert 'Uygulandı' not in control.inner_text()
                            elif kind == 'slow':
                                state['phase'] = 'applied'
                                page.clock.fast_forward(1000)
                                for _ in range(20):
                                    if state.get('held_status'): break
                                    time.sleep(.02); page.evaluate('0')
                                assert state.get('held_status')
                                page.clock.fast_forward(2000)
                                assert len(reads) == 1, 'Never overlap status requests'
                                route, rows, headers = state['held_status']
                                route.fulfill(status=200, headers=headers, content_type='application/json', body=json.dumps(rows))
                                expect(control).to_contain_text('Uygulandı')
                            elif kind == 'unmount':
                                page.goto(origin + '/muzik')
                                page.clock.fast_forward(5000)
                                assert not reads, reads
                            elif kind == 'hidden':
                                page.evaluate("Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'))")
                                page.clock.fast_forward(5000)
                                assert not reads, reads
                                state['phase'] = 'applied'
                                page.evaluate("Object.defineProperty(document,'hidden',{configurable:true,value:false});document.dispatchEvent(new Event('visibilitychange'))")
                                page.clock.fast_forward(1)
                                expect(control).to_contain_text('Uygulandı')
                            elif kind == 'expiry':
                                page.clock.fast_forward(61000)
                                expect(control).to_contain_text('Süre doldu')
                                assert 'Uygulandı' not in control.inner_text()
                            elif kind == 'network':
                                state['status_errors'] = True
                                for _ in range(3):
                                    page.clock.fast_forward(4000)
                                    time.sleep(.05); page.evaluate('0')
                                expect(control).to_contain_text('Komut sonucu alınamadı')
                                assert len(writes) == 1
                                assert len(reads) <= 4, reads
                            else:
                                if kind == 'dispatched':
                                    state['phase'] = 'dispatched'
                                    page.clock.fast_forward(1000)
                                    expect(control).to_contain_text('Player onayı bekleniyor')
                                    assert 'Uygulandı' not in control.inner_text()
                                state['phase'] = 'failed' if kind == 'failed' else 'applied'
                                elapsed = None
                                for tick in range(1, 13):
                                    page.clock.fast_forward(1000)
                                    time.sleep(.05); page.evaluate('0')
                                    text = control.inner_text()
                                    expected = 'Uygulanamadı' if kind == 'failed' else 'Cihaz çevrimdışı' if kind == 'offline' else 'Komut değişti' if kind == 'superseded' else 'Komut sonucu alınamadı' if kind == 'denied' else 'Uygulandı'
                                    try:
                                        # Let the actual local HTTP response and
                                        # React commit settle without advancing
                                        # the virtual polling clock a second time.
                                        expect(control).to_contain_text(expected, timeout=500)
                                        text = control.inner_text()
                                        elapsed = tick * 1000
                                        break
                                    except AssertionError:
                                        pass
                                assert elapsed is not None, control.inner_text()
                                if not args.baseline:
                                    assert elapsed <= 1000, (kind, elapsed)
                                    assert state['full'] == 1, 'ACK tracking must not reload the fleet'
                                    if kind in ('failed', 'offline', 'superseded', 'denied'):
                                        assert 'Uygulandı' not in text
                                        expect(control.get_by_test_id('music-confirmation-own-device')).to_have_count(0)
                                    elif action == 'pause':
                                        expect(control).to_contain_text('Duraklatıldı (Player komut onayı)')
                                        expect(control.get_by_test_id('music-telemetry-own-device')).to_contain_text('Çalıyor')
                                    elif action == 'play':
                                        expect(control).to_contain_text('Devam komutu uygulandı')
                                    if kind == 'batch': assert reads == [['own-device', 'second-device']], reads
                                    count = len(reads)
                                    page.clock.fast_forward(3000)
                                    time.sleep(.05); page.evaluate('0')
                                    assert len(reads) == count, 'Fast reads stop after terminal ACK'
                                    if kind == 'stale':
                                        state['phase'] = 'pending'  # Late older fleet response.
                                        page.clock.fast_forward(10000)
                                        expect(control).to_contain_text('Uygulandı')
                                        expect(control.get_by_role('button', name='Çal', exact=True)).to_be_enabled()
                                    if kind == 'old-command':
                                        state['hold_full'] = True
                                        page.get_by_test_id('sync-devices-button').click()
                                        for _ in range(20):
                                            if state.get('old_full'): break
                                            time.sleep(.02); page.evaluate('0')
                                        assert state.get('old_full')
                                        state['phase'] = 'pending'
                                        control.get_by_role('button', name='Çal', exact=True).click()
                                        expect(control).to_contain_text('Komut bekliyor')
                                        state['phase'] = 'applied'
                                        page.clock.fast_forward(1000)
                                        expect(control).to_contain_text('Devam komutu uygulandı')
                                        route, row, headers = state['old_full']
                                        route.fulfill(status=200, headers=headers, content_type='application/json', body=json.dumps([row]))
                                        expect(control).to_contain_text('Devam komutu uygulandı')
                                        expect(control.get_by_role('button', name='Duraklat', exact=True)).to_be_enabled()
                                results.append({'role': role, 'case': kind, 'ack_to_panel_ms': elapsed})
                            assert len(writes) == (2 if kind in ('batch','old-command') else 1), 'Never resend a music command'
                            assert not errors, errors
                            if kind in ('hidden', 'unmount', 'expiry', 'network', 'session', 'slow'): results.append({'role': role, 'case': kind, 'passed': True})
                        finally: context.close()
            finally: browser.close()
    finally:
        server.shutdown(); server.server_close(); worker.join(3)
    print(json.dumps({'baseline': args.baseline, 'passed': len(results), 'results': results}, ensure_ascii=True, indent=2))


if __name__ == '__main__': main()
