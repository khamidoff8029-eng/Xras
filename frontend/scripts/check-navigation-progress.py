"""Synthetic-only browser acceptance: preparation is never confused with playing."""
from pathlib import Path
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlparse
import json,sys,threading
from playwright.sync_api import sync_playwright,expect
build=Path(sys.argv[1]).resolve()
class Handler(SimpleHTTPRequestHandler):
 def __init__(self,*a,**kw):super().__init__(*a,directory=str(build),**kw)
 def do_GET(self):
  if not Path(self.translate_path(self.path)).is_file():self.path='/index.html'
  super().do_GET()
 def log_message(self,*a):pass
server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start();origin='http://127.0.0.1:'+str(server.server_port)
results=[]
try:
 with sync_playwright() as p:
  browser=p.chromium.launch(channel='msedge',headless=True)
  for role in ('xras','manager'):
   context=browser.new_context();context.add_init_script('sessionStorage.setItem("xras_auth",'+json.dumps(json.dumps({'token':'synthetic','user':{'id':role,'role':role,'customer_id':'own','name':'Synthetic'}}))+');')
   page=context.new_page();page.clock.install();writes=[];errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   device={'id':'d','customer_id':'own','name':'Device A','activated':True,'status':'online','music_control_version':1,'playback_state':'playing',
    'playback_progress':{'transition_protocol':1,'transition':{'phase':'received','bytes_received':0}}}
   def route(rt):
    request=rt.request;path=urlparse(request.url).path
    if not path.startswith('/api/'):
     if request.url.startswith(origin):rt.continue_()
     else:rt.fulfill(status=200,body='')
     return
    headers={'Access-Control-Allow-Origin':origin,'Access-Control-Allow-Headers':'authorization,content-type','Access-Control-Allow-Methods':'GET,POST,OPTIONS'}
    def reply(value,status=200):rt.fulfill(status=status,headers=headers,content_type='application/json',body=json.dumps(value))
    if request.method=='OPTIONS':reply({},204);return
    assert request.headers.get('authorization')=='Bearer synthetic'
    if path.endswith('/music'):
     writes.append(request.post_data_json)
     device['music_command']={'id':format(len(writes),'032x'),'action':writes[-1]['action'],'status':'pending','expires_at':'2099-01-01T00:00:00+00:00','timeout_seconds':900}
     reply(device['music_command']);return
    if path=='/api/operations/device-telemetry':reply([device]);return
    reply([device] if path=='/api/devices' else [])
   page.route('**/*',route);page.goto(origin+'/cihazlar');control=page.get_by_label('Device A müzik kontrolü',exact=True)
   control.get_by_role('button',name='Sonraki',exact=True).click()
   expect(page.get_by_test_id('transition-d')).to_contain_text('Player’a ulaştı')
   device['music_command']['status']='dispatched';device['playback_progress']['transition']={'phase':'preparing','bytes_received':524288,'bytes_total':1048576}
   page.clock.run_for(1100);expect(page.get_by_test_id('transition-d')).to_contain_text('%50')
   expect(control.get_by_role('button',name='Önceki',exact=True)).to_be_enabled()
   expect(control.get_by_role('button',name='Duraklat',exact=True)).to_be_enabled()
   device['playback_progress']['transition']['bytes_received']=1048576
   page.clock.run_for(1100);expect(page.get_by_test_id('transition-d')).to_contain_text('%100');expect(page.get_by_test_id('transition-d')).not_to_contain_text('Yeni parça çalıyor')
   control.get_by_role('button',name='Önceki',exact=True).click();assert len(writes)==2
   device['music_command']['status']='applied';device['playback_progress']['transition']['phase']='paused'
   page.clock.run_for(1100);expect(page.get_by_test_id('transition-d')).to_contain_text('duraklatıldı');expect(page.get_by_test_id('transition-d')).not_to_contain_text('Yeni parça çalıyor')
   device['playback_progress']['transition']['phase']='playing';device['music_command']['status']='dispatched'
   control.get_by_role('button',name='Sonraki',exact=True).click();page.clock.run_for(1100)
   expect(page.get_by_test_id('transition-d')).to_contain_text('Yeni parça çalıyor')
   assert not errors,errors;results.append(role+': received, 50/100% preparation, interrupt, paused ACK and actual playing');context.close()
  browser.close()
 print(json.dumps({'result':'PASS','checks':results}))
finally:server.shutdown();server.server_close()
