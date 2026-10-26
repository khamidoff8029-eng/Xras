"""Real built dashboard acceptance. Every API is intercepted; no live data."""
import json,sys,threading
from pathlib import Path
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlparse,parse_qs
from playwright.sync_api import sync_playwright,expect
build=Path(sys.argv[1]).resolve();out=Path(sys.argv[2]).resolve();out.mkdir(exist_ok=True,parents=True)
class Handler(SimpleHTTPRequestHandler):
 def __init__(self,*a,**kw):super().__init__(*a,directory=str(build),**kw)
 def do_GET(self):
  if not Path(self.translate_path(self.path)).is_file():self.path='/index.html'
  super().do_GET()
 def log_message(self,*a):pass
s=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=s.serve_forever,daemon=True).start();origin=f'http://127.0.0.1:{s.server_port}';passed=[]
try:
 with sync_playwright() as p:
  browser=p.chromium.launch(channel='msedge',headless=True)
  for role in ('xras','manager'):
   ctx=browser.new_context(viewport={'width':1600,'height':1100})
   auth={'token':'synthetic-'+role,'user':{'id':role,'name':'Demo Yönetici','role':role,'customer_id':'own' if role=='manager' else None}}
   ctx.add_init_script('sessionStorage.setItem("xras_auth",'+json.dumps(json.dumps(auth))+');')
   page=ctx.new_page();page.clock.install();errors=[];writes=[];page.on('pageerror',lambda e:errors.append(str(e)))
   device={'id':'own-device','name':'Demo Player','customer_id':'own','branch_id':'branch-a','branch_name':'Merkez Şube','volume':65,'last_seen':'2026-10-24T19:00:00+00:00','status':'online','activated':True,'music_control_version':1,'playback_state':'playing','current_track_id':'track-a','current_track_title':'Golden Hour','current_track_artist':'Lounge Collective','active_playlist_name':'Günlük Akış','music_command':None}
   second={**device,'id':'second','name':'İkinci Cihaz','branch_id':'branch-b','branch_name':'Sahil Şube','current_track_title':'Second Track','playback_state':'paused'}
   foreign={**device,'id':'foreign','customer_id':'other','name':'Başka Müşteri'}
   state={'reject':False,'fail_read':False}
   def route(rt):
    q=rt.request;u=urlparse(q.url);path=u.path
    if not path.startswith('/api/'):
     if q.url.startswith(origin+'/'):rt.continue_()
     else:rt.fulfill(status=200,body='')
     return
    h={'Access-Control-Allow-Origin':origin,'Access-Control-Allow-Headers':'Authorization,Content-Type','Access-Control-Allow-Methods':'GET,POST,OPTIONS'}
    def respond(data,status=200):rt.fulfill(status=status,headers=h,content_type='application/json',body=json.dumps(data))
    if q.method=='OPTIONS':rt.fulfill(status=204,headers=h);return
    assert q.headers.get('authorization')=='Bearer synthetic-'+role
    if path.startswith('/api/devices/') and path.endswith('/music'):
     assert path=='/api/devices/own-device/music'
     writes.append(q.post_data_json)
     if state['reject']:respond({'detail':'Kontrol reddedildi'},409)
     else:
      device['music_command']={'id':'cmd'+str(len(writes)),**q.post_data_json,'status':'pending','expires_at':'2099-01-01T00:00:00+00:00'}
      respond(device['music_command'])
    elif path=='/api/devices':
     if role=='manager':assert parse_qs(u.query)['customer_id']==['own']
     if state['fail_read']:respond({'detail':'Test unavailable'},503)
     else:respond([device,second,foreign]+[{**device,'id':'demo-'+str(i),'name':'XR-00'+str(i),'status':'offline' if i==5 else 'online','current_track_title':['Acoustic Morning','Jazz Classics','Deep House','Lo-Fi Essentials','Quiet Hours'][i-3]} for i in range(3,8)]) # Defensive UI filtering, even for a malformed response.
    elif path=='/api/operations/device-telemetry':respond([device,second])
    elif path=='/api/operations/status':respond({'health':{'status':'ready','checks':{}},'alerts':[]})
    elif path=='/api/tracks':
     assert parse_qs(u.query)['customer_id'] in (['own'],['other'])
     respond([{'id':'track-a','customer_id':parse_qs(u.query)['customer_id'][0],'duration':'4:12'}])
    elif path=='/api/dashboard/summary':respond({'total_customers':4,'total_branches':12,'online_devices':18,'offline_devices':2,'active_playlists':6,'scheduled_announcements':3})
    elif path=='/api/schedules':respond([])
    else:raise AssertionError('Unexpected API '+path)
   page.route('**/*',route);page.goto(origin+'/')
   player=page.get_by_test_id('now-playing');expect(player).to_be_visible()
   expect(page.get_by_test_id('playing-title')).to_have_text('Golden Hour')
   expect(page.get_by_test_id('playing-duration')).to_have_text('4:12')
   expect(page.get_by_test_id('playing-elapsed')).to_have_text('—:—')
   expect(page.get_by_test_id('playing-toggle')).to_have_attribute('aria-label','Duraklat')
   assert page.get_by_test_id('playing-device').locator('option[value="foreign"]').count()==(1 if role=='xras' else 0)
   assert not page.get_by_role('progressbar').get_attribute('aria-valuenow'),'Must not fabricate progress'
   passed.append(role+': scoped devices, real track metadata, unknown progress is explicit')
   page.get_by_label('Dashboard arama',exact=True).fill('İkinci');expect(page.locator('tbody tr')).to_have_count(1)
   page.get_by_label('Dashboard arama',exact=True).fill('')
   expect(page.get_by_test_id('metric-now-playing')).to_contain_text('Golden Hour')
   expect(page.get_by_test_id('now-playing')).to_be_visible()
   page.screenshot(path=str(out/(role+'-dashboard-collapsed.png')),full_page=True,animations='disabled')
   sidebar=page.get_by_test_id('desktop-sidebar');sidebar.hover();page.clock.fast_forward(300)
   assert sidebar.bounding_box()['x']+sidebar.bounding_box()['width']<=page.locator('.xras-main').bounding_box()['x'],'Hover must reserve content space'
   page.get_by_test_id('sidebar-pin').click();page.mouse.click(1100,1000);page.clock.fast_forward(300)
   page.screenshot(path=str(out/(role+'-dashboard-pinned.png')),full_page=True,animations='disabled')
   passed.append(role+': expanded menu does not cover content')
   for action,testid in [('pause','playing-toggle'),('play','playing-toggle'),('previous','playing-previous'),('next','playing-next')]:
    page.get_by_test_id(testid).click();assert writes[-1]=={'action':action}
    expect(page.get_by_test_id('playing-next')).to_be_disabled()
    # A successful HTTP response does not change reported playback state.
    expect(page.get_by_test_id('playing-toggle')).to_have_attribute('aria-label','Duraklat' if device['playback_state']=='playing' else 'Çal')
    device['music_command']['status']='applied'
    if action=='pause':device['playback_state']='paused'
    elif action=='play':device['playback_state']='playing'
    elif action=='next':device.update(current_track_title='Next Track',current_track_artist='Next Artist')
    page.clock.fast_forward(1100);expect(page.get_by_test_id('playing-command')).to_have_text('Uygulandı')
    page.clock.fast_forward(10000)
   # A later local Player change supersedes the acknowledged panel action.
   device.update(playback_state='paused',last_seen='2026-10-24T19:01:00+00:00')
   page.clock.fast_forward(11000);expect(page.get_by_test_id('playing-toggle')).to_have_attribute('aria-label','Çal')
   device.update(playback_state='playing',last_seen='2026-10-24T19:02:00+00:00')
   page.clock.fast_forward(11000);expect(page.get_by_test_id('playing-toggle')).to_have_attribute('aria-label','Duraklat')
   expect(page.get_by_test_id('playing-title')).to_have_text('Next Track')
   passed.append(role+': four commands, pending lock, no optimistic playback, ACK/track sync')
   page.get_by_test_id('playing-device').select_option('second');expect(page.get_by_test_id('playing-title')).to_have_text('Second Track');expect(page.get_by_test_id('playing-toggle')).to_have_attribute('aria-label','Çal')
   page.get_by_test_id('playing-device').select_option('own-device');expect(page.get_by_test_id('playing-title')).to_have_text('Next Track')
   page.get_by_label('Cihaz ara',exact=True).fill('İkinci');expect(page.locator('tbody tr')).to_have_count(1)
   page.get_by_label('Cihaz ara',exact=True).fill('')
   page.get_by_label('Durum filtresi').select_option('offline');expect(page.locator('tbody tr')).to_have_count(1)
   page.get_by_label('Durum filtresi').select_option('')
   page.get_by_label('Şube filtresi').select_option('branch-b');expect(page.locator('tbody tr')).to_have_count(1)
   page.get_by_test_id('dashboard-device-row-second').get_by_role('button').click();expect(page.get_by_test_id('playing-title')).to_have_text('Second Track')
   page.get_by_label('Şube filtresi').select_option('');page.get_by_test_id('playing-device').select_option('own-device')
   passed.append(role+': working header search, table filters and row-to-player selection')
   for change in ({'status':'offline'},{'status':'online','activated':False},{'activated':True,'music_control_version':None}):
    device.update(change);page.clock.fast_forward(11000);expect(page.get_by_test_id('playing-toggle')).to_be_disabled();expect(page.get_by_test_id('playing-next')).to_be_disabled()
   device.update(music_control_version=1);state['fail_read']=True;page.clock.fast_forward(11000);expect(page.get_by_test_id('playing-toggle')).to_be_disabled();expect(player).to_contain_text('Cihaz verisi güncellenemedi')
   state['fail_read']=False;page.clock.fast_forward(11000);expect(page.get_by_test_id('playing-next')).to_be_enabled()
   passed.append(role+': selection, offline, inactive, old runtime and failed polling safety')
   state['reject']=True;n=len(writes);page.get_by_test_id('playing-next').click();expect(player).to_contain_text('Kontrol reddedildi');page.clock.fast_forward(21000);assert len(writes)==n+1,'No automatic retry'
   passed.append(role+': rejected command is visible and never retried')
   page.screenshot(path=str(out/(role+'-dashboard-command-rejected.png')),full_page=True,animations='disabled')
   page.get_by_test_id('playing-device').select_option('second')
   page.get_by_test_id('playing-device').select_option('own-device')
   expect(player).not_to_contain_text('Kontrol reddedildi')
   page.set_viewport_size({'width':390,'height':844});page.get_by_test_id('mobile-menu-button').click();page.clock.fast_forward(1000)
   page.screenshot(path=str(out/(role+'-dashboard-mobile-menu.png')),full_page=True,animations='disabled')
   page.keyboard.press('Escape');page.clock.fast_forward(1000)
   assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),'Mobile overflow'
   page.screenshot(path=str(out/(role+'-dashboard-mobile.png')),full_page=True,animations='disabled')
   passed.append(role+': mobile navigation and layout')
   assert not errors,errors;ctx.close()
  browser.close()
 (out/'dashboard-player.json').write_text(json.dumps({'result':'PASS','checks':passed},indent=2),encoding='utf-8');print(json.dumps({'result':'PASS','checks':passed}))
finally:s.shutdown();s.server_close()
