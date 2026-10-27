"""Automation form acceptance with synthetic accounts and blocked external traffic."""
import json,sys,threading
from pathlib import Path
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright,expect
build=Path(sys.argv[1]).resolve()
class Handler(SimpleHTTPRequestHandler):
 def __init__(self,*a,**kw):super().__init__(*a,directory=str(build),**kw)
 def do_GET(self):
  if not Path(self.translate_path(self.path)).is_file():self.path='/index.html'
  super().do_GET()
 def log_message(self,*a):pass
s=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=s.serve_forever,daemon=True).start();origin=f'http://127.0.0.1:{s.server_port}'
passed=[]
try:
 with sync_playwright() as pw:
  browser=pw.chromium.launch(channel='msedge',headless=True)
  try:
   for role in ('xras','manager'):
    ctx=browser.new_context();ctx.add_init_script('sessionStorage.setItem("xras_auth",'+json.dumps(json.dumps({'token':'synthetic','user':{'id':role,'role':role,'name':'Test','customer_id':'own'}}))+');')
    page=ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    program={'enabled':True,'start':'09:00','end':'21:35','prayer_enabled':False,'provider':'diyanet','location_id':'','latitude':41,'longitude':29,'method':13,'duration_minutes':5,'durations':{},'day_durations':{},'warning_announcement_id':None,'offline_days':7}
    days={};writes=[]
    def route(rt):
     q=rt.request;path=urlparse(q.url).path
     if not path.startswith('/api/'):
      if q.url.startswith(origin):rt.continue_()
      else:rt.fulfill(status=200,body='')
      return
     headers={'Access-Control-Allow-Origin':origin,'Access-Control-Allow-Headers':'Authorization,Content-Type','Access-Control-Allow-Methods':'GET,PUT,POST,OPTIONS'}
     def respond(data):rt.fulfill(status=200,headers=headers,content_type='application/json',body=json.dumps(data))
     if q.method=='OPTIONS':rt.fulfill(status=204,headers=headers);return
     assert q.headers.get('authorization')=='Bearer synthetic'
     if path=='/api/automation' and q.method=='PUT':
      body=q.post_data_json;assert body['customer_id']=='own' and body.get('branch_id')=='branch';program.update(body['program']);writes.append(body);respond({'ok':True});return
     if path=='/api/automation/calendar':
      body=q.post_data_json;assert body['customer_id']=='own';days.update(body['days']);respond({'ok':True});return
     if path.startswith('/api/automation'):
      respond({'program':program,'inherited':True,'calendar':{'days':days,'source':'Aladhan hesaplanmış vakitler' if program['provider']=='aladhan' else 'Elle girilen vakitler','official_verified':False}});return
     data={'/api/customers':[{'id':'own','name':'Own'}],'/api/branches':[{'id':'branch','name':'Own Branch','customer_id':'own'},{'id':'foreign','name':'FOREIGN BRANCH','customer_id':'other'}],
       '/api/announcements':[{'id':'warn','name':'Hazır Anons','customer_id':'own','has_file':True,'active':True},{'id':'foreign-ann','name':'FOREIGN ANN','customer_id':'other','has_file':True}]}.get(path,[])
     respond(data)
    page.route('**/*',route);page.goto(origin+'/zamanlama')
    panel=page.get_by_test_id('automation-panel');panel.get_by_role('button',name='Günlük Müzik ve Ezan Programı göster',exact=True).click()
    if role=='xras':panel.get_by_label('Program müşterisi').select_option('own')
    panel.get_by_label('Program şubesi').select_option('branch')
    expect(panel.get_by_label('Program başlangıcı')).to_have_value('09:00');expect(panel.get_by_label('Program kapanışı')).to_have_value('21:35')
    expect(panel).not_to_contain_text('FOREIGN')
    panel.get_by_label('Program başlangıcı').fill('10:00');panel.get_by_label('Program kapanışı').fill('20:35')
    panel.get_by_label('Vakit kaynağı').select_option('manual')
    panel.get_by_label('Ezan molaları ve üç dakika anonsu',exact=True).check();panel.get_by_label('Ezan öncesi anons').select_option('warn')
    panel.get_by_role('button',name='Programı Kaydet',exact=True).click();expect(panel).to_contain_text('Program kaydedildi')
    assert writes[-1]['program']['warning_announcement_id']=='warn'
    panel.get_by_label('Vakit günü').fill('2026-10-26')
    for label,value in [('İmsak','05:55'),('Öğle','13:00'),('İkindi','16:00'),('Akşam','18:00'),('Yatsı','20:00')]:panel.get_by_label(label+' vakti',exact=True).fill(value)
    panel.get_by_label('Öğle tahmini süresi').fill('7');panel.get_by_role('button',name='Programı Kaydet',exact=True).click();expect(panel).to_contain_text('Program kaydedildi')
    # Save the date values after the policy reload; provider days remain independent.
    for label,value in [('İmsak','05:55'),('Öğle','13:00'),('İkindi','16:00'),('Akşam','18:00'),('Yatsı','20:00')]:panel.get_by_label(label+' vakti',exact=True).fill(value)
    panel.get_by_role('button',name='Bu Günün Vakitlerini Kaydet',exact=True).click();expect(panel).to_contain_text('Günlük vakitler kaydedildi')
    assert days['2026-10-26']['dhuhr']=='13:00' and writes[-1]['program']['day_durations']['2026-10-26']['dhuhr']==7
    expect(panel.get_by_test_id('prayer-source')).to_contain_text('resmî Diyanet doğrulaması yok')
    panel.get_by_label('Vakit kaynağı').select_option('aladhan');panel.get_by_role('button',name='Programı Kaydet',exact=True).click();expect(panel.get_by_test_id('prayer-source')).to_contain_text('Aladhan hesaplanmış')
    assert not errors,errors;passed.append(role+': defaults, scoped settings, warning selection, per-day time/duration and honest source label');ctx.close()
  finally:browser.close()
 print(json.dumps({'result':'PASS','checks':passed}))
finally:s.shutdown();s.server_close()
