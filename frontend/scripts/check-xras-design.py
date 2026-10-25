import json,threading,sys,time
from pathlib import Path
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright,expect
build=Path(sys.argv[1]).resolve(); r=Path(sys.argv[2]).resolve(); r.mkdir(parents=True,exist_ok=True)
class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):super().__init__(*args,directory=str(build),**kwargs)
    def do_GET(self):
        if not Path(self.translate_path(self.path)).is_file():self.path='/index.html'
        super().do_GET()
    def log_message(self,*args):pass
s=ThreadingHTTPServer(('127.0.0.1',0),Handler); threading.Thread(target=s.serve_forever,daemon=True).start()
origin=f'http://127.0.0.1:{s.server_port}'; passed=[]
try:
 with sync_playwright() as p:
  browser=p.chromium.launch(channel='msedge',headless=True)
  for role in ('xras','manager'):
   for mobile in (False,True):
    ctx=browser.new_context(viewport={'width':390 if mobile else 1440,'height':900})
    page=ctx.new_page(); errors=[]; page.on('pageerror',lambda e:errors.append(str(e)))
    def route(rt):
     q=rt.request; path=urlparse(q.url).path
     if not path.startswith('/api/'):
      if q.url.startswith(origin):rt.continue_()
      else:rt.fulfill(status=200,body='')
      return
     headers={'Access-Control-Allow-Origin':origin,'Access-Control-Allow-Headers':'Authorization,Content-Type','Access-Control-Allow-Methods':'GET,OPTIONS'}
     if q.method=='OPTIONS':rt.fulfill(status=204,headers=headers);return
     assert q.method=='GET','Unexpected application write'
     data=[]
     if path=='/api/dashboard/summary':data={'total_customers':4,'total_branches':12,'online_devices':18,'offline_devices':2,'active_playlists':6,'scheduled_announcements':3}
     elif path=='/api/devices':data=[{'id':'preview','name':'Demo Player','status':'online','volume':65,'current_playlist':'Günlük Akış'}]
     rt.fulfill(status=200,headers=headers,content_type='application/json',body=json.dumps(data))
    page.route('**/*',route)
    page.goto(origin+'/giris')
    page.evaluate('(role)=>sessionStorage.setItem("xras_auth",JSON.stringify({token:"synthetic",user:{id:"preview",name:"Demo Yönetici",role,customer_id:role==="manager"?"preview":null}}))',role)
    page.goto(origin+'/');expect(page.get_by_test_id('metric-online-devices')).to_be_visible()
    assert page.locator('.xras-shell').evaluate('(el)=>getComputedStyle(el).backgroundColor')=='rgb(8, 8, 8)'
    if mobile:
     expect(page.get_by_test_id('desktop-sidebar')).to_be_hidden()
     page.get_by_test_id('mobile-menu-button').click()
     dialog=page.get_by_role('dialog');expect(dialog).to_be_visible()
     expect(dialog.get_by_test_id('nav-customers')).to_have_count(1 if role=='xras' else 0)
     page.wait_for_timeout(600)
     assert abs(dialog.bounding_box()['x'])<1, 'Drawer must finish opening inside viewport'
     page.screenshot(path=str(r/f'evidence/{role}-mobile-menu.png'),full_page=True,animations='disabled')
     dialog.get_by_test_id('nav-branches').click();expect(dialog).to_be_hidden()
     expect(page).to_have_url(origin+'/subeler')
     passed.append(role+'/mobile: drawer, role menu, navigation close')
    else:
     aside=page.get_by_test_id('desktop-sidebar')
     page.mouse.move(1000,800);page.wait_for_timeout(250)
     assert round(aside.bounding_box()['width'])==80
     expect(aside.get_by_test_id('nav-customers')).to_have_count(1 if role=='xras' else 0)
     page.screenshot(path=str(r/f'evidence/{role}-desktop-collapsed.png'),full_page=True)
     aside.hover();page.wait_for_timeout(250);assert round(aside.bounding_box()['width'])==288
     page.screenshot(path=str(r/f'evidence/{role}-desktop-hover.png'),full_page=True)
     page.get_by_test_id('sidebar-pin').click();page.mouse.click(1100,700);page.wait_for_timeout(250)
     assert round(aside.bounding_box()['width'])==288
     assert page.locator('.xras-workspace').evaluate('(e)=>getComputedStyle(e).paddingLeft')=='288px'
     page.reload();expect(page.get_by_test_id('sidebar-pin')).to_have_attribute('aria-pressed','true')
     page.screenshot(path=str(r/f'evidence/{role}-desktop-pinned.png'),full_page=True)
     page.get_by_test_id('sidebar-pin').click();page.mouse.click(1100,700);page.wait_for_timeout(250)
     assert round(aside.bounding_box()['width'])==80
     passed.append(role+'/desktop: collapse, hover, pin persistence, unpin, black shell')
    if role=='manager':
     page.goto(origin+'/musteriler');expect(page).to_have_url(origin+'/')
     passed.append('manager: direct admin route denied')
    assert not errors,errors
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'),'Horizontal overflow'
    ctx.close()
  browser.close()
 (r/'evidence/design-browser.json').write_text(json.dumps({'passed':passed,'result':'PASS'},indent=2),encoding='utf-8')
 print(json.dumps({'result':'PASS','checks':passed}))
finally:s.shutdown()
