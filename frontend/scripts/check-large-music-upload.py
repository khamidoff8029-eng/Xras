"""Built UI: size boundary and progress, without allocating a 500 MiB browser file."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect

directory = str(Path(sys.argv[1]).resolve())
class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs): super().__init__(*args,directory=directory,**kwargs)
    def do_GET(self):
        if not Path(self.translate_path(self.path)).is_file(): self.path='/index.html'
        super().do_GET()
    def log_message(self,*args): pass
server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
origin='http://127.0.0.1:%d'%server.server_port
results=[]
try:
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        try:
            for size in (500*1024*1024+1,500*1024*1024,26*1024*1024):
                context=browser.new_context()
                auth={'token':'synthetic','user':{'id':'manager','role':'manager','customer_id':'own'}}
                context.add_init_script('sessionStorage.setItem("xras_auth",'+json.dumps(json.dumps(auth))+');')
                context.add_init_script('''(() => {
                    const open=XMLHttpRequest.prototype.open,send=XMLHttpRequest.prototype.send;
                    XMLHttpRequest.prototype.open=function(method,url,...args){
                        this.__largeUpload=String(url).endsWith('/tracks/upload');
                        return open.call(this,method,url,...args);
                    };
                    XMLHttpRequest.prototype.send=function(body){
                        if(this.__largeUpload)window.__uploadXHR=this;
                        return send.call(this,body);
                    };
                })();''')
                page=context.new_page(); errors=[]; writes=[]; held=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                def route_api(route):
                    request,path=route.request,urlparse(route.request.url).path
                    if not path.startswith('/api/'):
                        if request.url.startswith(origin):route.continue_()
                        else:route.fulfill(status=200,body='')
                        return
                    headers={'Access-Control-Allow-Origin':origin,'Access-Control-Allow-Headers':'Authorization,Content-Type',
                             'Access-Control-Allow-Methods':'GET,POST,OPTIONS'}
                    if request.method=='OPTIONS':route.fulfill(status=204,headers=headers);return
                    if path=='/api/tracks/upload':
                        writes.append(request.post_data_buffer);held.append((route,headers));return
                    assert request.method=='GET',path  # Large files must not be uploaded twice for metadata.
                    route.fulfill(status=200,content_type='application/json',body='[]',headers=headers)
                page.route('**/*',route_api)
                page.goto(origin+'/muzik')
                page.get_by_test_id('add-track-button').click()
                selector=page.get_by_test_id('track-form-dialog-field-audio_file')
                selector.evaluate('''(input,size)=>{
                    const file=new File([new Uint8Array(16)],'large.mp3',{type:'audio/mpeg'});
                    Object.defineProperty(file,'size',{value:size});
                    const data=new DataTransfer();data.items.add(file);input.files=data.files;
                    Object.defineProperty(input.files[0],'size',{value:size});
                    input.dispatchEvent(new Event('change',{bubbles:true}));
                }''',size)
                page.get_by_test_id('track-form-dialog-field-title').fill('Large Track')
                submit=page.get_by_test_id('track-form-dialog-submit')
                expect(submit).to_be_enabled();submit.click()
                if size>500*1024*1024:
                    expect(page.get_by_text('Müzik dosyası 500 MiB sınırını aşıyor.',exact=True).first).to_be_visible()
                    assert not writes
                    results.append('over 500 MiB rejected before POST')
                else:
                    # Interception intentionally holds the transport. Exercise
                    # the real XHR progress listener with a synthetic event;
                    # 100% sent must still wait for the server's result.
                    expect(page.get_by_test_id('track-upload-progress')).to_contain_text('Dosya gönderiliyor')
                    page.evaluate("window.__uploadXHR.upload.dispatchEvent(new ProgressEvent('progress',{lengthComputable:true,loaded:100,total:100}))")
                    expect(page.get_by_test_id('track-upload-progress')).to_contain_text('Dosya gönderildi; sunucu doğrulaması ve kayıt bekleniyor.')
                    expect(submit).to_be_disabled()
                    assert len(writes)==1
                    route,headers=held.pop()
                    route.fulfill(status=500,headers=headers,content_type='application/json',body=json.dumps({'detail':'Synthetic storage failure'}))
                    expect(page.get_by_test_id('track-form-dialog')).to_be_visible()
                    expect(submit).to_be_enabled()
                    expect(page.get_by_text('Synthetic storage failure',exact=True)).to_be_visible()
                    assert len(writes)==1,'Never retry a failed upload automatically'
                    results.append(str(size)+': accepted size, progress, failure retained; no metadata POST/retry')
                assert not errors,errors
                context.close()
        finally:browser.close()
finally:server.shutdown();server.server_close();thread.join(3)
print(json.dumps({'passed':len(results),'results':results},indent=2))
