"""Built UI, synthetic API and fake clock only. No live traffic or large allocations."""
import json,re,sys,threading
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
 with sync_playwright() as p:
  browser=p.chromium.launch(channel='msedge',headless=True)
  try:
   for role in ('xras','manager'):
    ctx=browser.new_context()
    ctx.add_init_script('sessionStorage.setItem("xras_auth",'+json.dumps(json.dumps({'token':'synthetic','user':{'id':role,'role':role,'customer_id':'own','name':'Synthetic'}}))+');')
    page=ctx.new_page();page.clock.install();errors=[];writes=[];uploads=[];page.on('pageerror',lambda e:errors.append(str(e)))
    albums=[{'id':'album','name':'Own Album','customer_id':'own'},{'id':'foreign-album','name':'FOREIGN ALBUM','customer_id':'other'}]
    tracks=[{'id':'a','title':'Song A','artist':'Artist','duration':'3:40:00','duration_seconds':13200,'customer_id':'own','album_id':'album','has_file':True},
            {'id':'b','title':'Song B','artist':'Artist','duration':'4:12','customer_id':'own'},
            {'id':'foreign','title':'FOREIGN TRACK','customer_id':'other','album_id':'foreign-album'}]
    playlists=[{'id':'p1','name':'Branch One List','customer_id':'own','track_ids':[],'active':True},{'id':'p2','name':'Branch Two List','customer_id':'own','track_ids':[],'active':True}]
    progress={'session_id':'a'*32,'sequence':1,'track_id':'a','position_ms':5075000,'duration_ms':13200000,'state':'playing','received_at':'2026-10-26T12:00:00+00:00'}
    device={'id':'device','customer_id':'own','branch_id':'branch1','name':'Player','current_playlist_id':'p1','activated':True,'status':'online','music_control_version':1,
            'current_track_id':'a','current_track_title':'Song A','current_track_artist':'Artist','playback_state':'playing','playback_progress':progress,'telemetry_server_time':progress['received_at']}
    devices=[device,{**device,'id':'device2','branch_id':'branch2','current_playlist_id':'p2'}]
    state={'outage':False}
    def route(rt):
     q=rt.request;path=urlparse(q.url).path
     if not path.startswith('/api/'):
      if q.url.startswith(origin):rt.continue_()
      else:rt.fulfill(status=200,body='')
      return
     h={'Access-Control-Allow-Origin':origin,'Access-Control-Allow-Headers':'Authorization,Content-Type','Access-Control-Allow-Methods':'GET,POST,PATCH,DELETE,OPTIONS'}
     def respond(data,status=200):rt.fulfill(status=status,headers=h,content_type='application/json',body=json.dumps(data))
     if q.method=='OPTIONS':rt.fulfill(status=204,headers=h);return
     assert q.headers.get('authorization')=='Bearer synthetic'
     if path=='/api/operations/device-telemetry':respond(devices if not state['outage'] else {'detail':'synthetic outage'},200 if not state['outage'] else 503);return
     if q.method=='GET':
      respond({'/api/albums':albums,'/api/tracks':tracks,'/api/playlists':playlists,'/api/devices':devices,
       '/api/branches':[{'id':'branch1','name':'Branch One','customer_id':'own','active':True},{'id':'branch2','name':'Branch Two','customer_id':'own','active':True}],
       '/api/customers':[{'id':'own','name':'Own','active':True},{'id':'other','name':'Other','active':True}],
       '/api/dashboard/summary':{'online_devices':2},'/api/operations/status':{'health':{'status':'ready'},'alerts':[]}}.get(path,[]));return
     if path=='/api/tracks/metadata':respond({'title':'Single upload','artist':'Artist','album':''});return
     if path=='/api/tracks/upload':
      raw=q.post_data_buffer;match=re.search(rb'name="album_id"\r\n\r\n([^\r]+)',raw)
      assert match and any(a['id']==match[1].decode() for a in albums)
      uploads.append(raw);track={'id':'u'+str(len(uploads)),'title':'Uploaded '+str(len(uploads)),'customer_id':'own','album_id':match[1].decode()};tracks.append(track);respond(track,201);return
     body=q.post_data_json if q.method!='DELETE' else {}
     writes.append((q.method,path,body))
     if path=='/api/albums' and q.method=='POST':
      album={'id':'new','customer_id':'own',**body};albums.append(album);respond(album,201)
     elif path=='/api/albums/new' and q.method=='PATCH':
      album=next(a for a in albums if a['id']=='new');album.update(body);respond(album)
     elif path=='/api/albums/new' and q.method=='DELETE':albums[:]=[a for a in albums if a['id']!='new'];respond({'ok':True})
     elif path=='/api/albums/album/tracks':
      for t in tracks:
       if t['id'] in body['track_ids']:t['album_id']='album'
      respond({'ok':True})
     elif path.endswith('/album-selection'):respond({'ok':True})
     else:raise AssertionError((q.method,path))
    page.route('**/*',route);page.goto(origin+'/muzik')
    manager=page.get_by_test_id('album-manager')
    if role=='xras':manager.get_by_label('Albüm müşterisi').select_option('own')
    manager.get_by_label('Albüm seçimi').select_option('album')
    expect(manager).not_to_contain_text('FOREIGN')
    manager.get_by_label(re.compile('Song A')).check();manager.get_by_role('button',name='Şube Listesine Ekle',exact=True).click()
    manager.get_by_label('Hedef şube').select_option('branch1');manager.get_by_role('button',name='Seçimi Listeye Ekle').click()
    expect(manager.get_by_label('Hedef şube')).to_have_count(0)
    assert writes[-1][2]=={'album_id':'album','whole_album':False,'track_ids':['a'],'branch_id':'branch1'}
    manager.get_by_label('Albümün tamamı (yeni parçalar otomatik eklensin)').check();manager.get_by_role('button',name='Şube Listesine Ekle',exact=True).click()
    manager.get_by_label('Hedef şube').select_option('branch2');manager.get_by_role('button',name='Seçimi Listeye Ekle').click()
    expect(manager.get_by_label('Hedef şube')).to_have_count(0);assert writes[-1][2]['whole_album'] is True and writes[-1][1]=='/api/playlists/p2/album-selection'
    manager.locator('summary').click();manager.get_by_label('Song B',exact=True).check();manager.get_by_role('button',name='Seçilenleri Albüme Taşı').click()
    expect(manager.get_by_label('Song B',exact=True)).to_have_count(0)
    manager.get_by_label('Albüme müzik yükle',exact=True).set_input_files([{'name':'one.wav','mimeType':'audio/wav','buffer':b'synthetic1'},{'name':'two.wav','mimeType':'audio/wav','buffer':b'synthetic2'}])
    manager.get_by_role('button',name='Dosyaları Sırayla Yükle').click();expect(manager.get_by_role('status')).to_contain_text('two.wav: Kaydedildi')
    assert len(uploads)==2;expect(manager.get_by_role('button',name='Dosyaları Sırayla Yükle')).to_be_disabled()
    manager.get_by_test_id('album-create').click();dialog=page.get_by_test_id('album-form-dialog');dialog.get_by_test_id('album-form-dialog-field-name').fill('New Album');dialog.get_by_test_id('album-form-dialog-submit').click();expect(dialog).to_be_hidden()
    manager.get_by_role('button',name='Albümü Düzenle').click();dialog.get_by_test_id('album-form-dialog-field-name').fill('Renamed Album');dialog.get_by_test_id('album-form-dialog-submit').click();expect(dialog).to_be_hidden();expect(manager.get_by_label('Albüm seçimi')).to_have_value('new')
    manager.get_by_role('button',name='Albümü Sil',exact=True).click();page.get_by_test_id('album-delete-confirm').click();expect(manager.get_by_label('Albüm seçimi')).to_have_value('')
    assert len(tracks)==5 and len(uploads)==2
    for create_new in (False,True):
     page.get_by_test_id('add-track-button').click()
     if role=='xras':
      page.get_by_test_id('track-form-dialog-field-customer_id').click();page.get_by_role('option',name='Own',exact=True).click()
     if create_new:page.get_by_test_id('track-form-dialog-field-new_album').fill('Uploaded Album')
     else:
      page.get_by_test_id('track-form-dialog-field-album_id').click();page.get_by_role('option',name='Own Album',exact=True).click()
     page.get_by_test_id('track-form-dialog-field-audio_file').set_input_files({'name':'single.wav','mimeType':'audio/wav','buffer':b'synthetic'})
     expect(page.get_by_test_id('track-form-dialog-field-title')).to_have_value('Single upload')
     page.get_by_test_id('track-form-dialog-submit').click();expect(page.get_by_test_id('track-form-dialog')).to_be_hidden()
    assert len(uploads)==4 and len(tracks)==7
    passed.append(role+': scoped album CRUD, subset/dynamic branch selection, existing references, sequential multi-upload')
    page.goto(origin+'/');expect(page.get_by_test_id('playing-elapsed')).to_have_text('01:24:35');expect(page.get_by_test_id('playing-duration')).to_have_text('03:40:00')
    page.clock.fast_forward(1100);expect(page.get_by_test_id('playing-elapsed')).to_have_text('01:24:36')
    progress.update(state='paused',position_ms=5076000,sequence=2);page.clock.fast_forward(5100)
    expect(page.get_by_test_id('playing-elapsed')).to_have_text('01:24:36');page.clock.fast_forward(2500);expect(page.get_by_test_id('playing-elapsed')).to_have_text('01:24:36')
    progress.update(state='playing',sequence=3);page.clock.fast_forward(5100);page.clock.fast_forward(1100)
    expect(page.get_by_test_id('playing-elapsed')).not_to_have_text('01:24:36')
    before_outage=page.get_by_test_id('playing-elapsed').inner_text()
    state['outage']=True;page.clock.fast_forward(5100);expect(page.get_by_test_id('progress-status')).to_contain_text('güncel değil')
    assert page.get_by_test_id('playing-elapsed').inner_text()>=before_outage,'Disconnect must not rewind the displayed position'
    stopped=page.get_by_test_id('playing-elapsed').inner_text();page.clock.fast_forward(2000);expect(page.get_by_test_id('playing-elapsed')).to_have_text(stopped)
    state['outage']=False;progress.update(position_ms=8000000,sequence=4);page.clock.fast_forward(5100);expect(page.get_by_test_id('playing-elapsed')).to_have_text(re.compile('02:13:2'))
    before=len(writes);page.get_by_role('progressbar').click();page.keyboard.press('ArrowRight');assert len(writes)==before
    assert not errors,errors
    passed.append(role+': HH:MM:SS, one-second interpolation, pause, resume, outage, reconnect and no seeking')
    ctx.close()
  finally:browser.close()
 print(json.dumps({'result':'PASS','checks':passed}))
finally:s.shutdown();s.server_close()
