"""Offline business/prayer policy. Python 3.8; no newer Windows APIs or dependencies."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import hashlib,json,os,re,threading,time
from delivery_journal import DeliveryJournal
from errors import PlayerError

TR=timezone(timedelta(hours=3))
DEFAULT={'enabled':True,'start':'09:00','end':'21:35','prayer_enabled':False,'duration_minutes':5,'durations':{}}
PRAYERS=('fajr','dhuhr','asr','maghrib','isha')
NAMES={'fajr':'İmsak','dhuhr':'Öğle','asr':'İkindi','maghrib':'Akşam','isha':'Yatsı'}

def at(day,clock):return datetime.strptime(day+' '+clock,'%Y-%m-%d %H:%M').replace(tzinfo=TR)

def evaluate(automation,now=None):
    now=(now or datetime.now(TR)).astimezone(TR);day=now.date().isoformat()
    p={**DEFAULT,**automation.get('program',{})};start,end=at(day,p['start']),at(day,p['end'])
    result={'phase':'open','message':'Çalışma programı açık','warning':None,'resume_at':None}
    if not p.get('enabled',True) or not start<=now<end:
        return {**result,'phase':'closed','message':'Çalışma saatleri dışında; müzik kapalı'}
    if not p.get('prayer_enabled'):return result
    values=automation.get('calendar',{}).get('days',{}).get(day)
    if not values or any(k not in values for k in PRAYERS):
        return {**result,'phase':'times_missing','message':'Bugün için doğrulanabilir vakit önbelleği yok; müzik bekliyor'}
    pauses=[];warnings=[]
    for prayer in PRAYERS:
        instant=at(day,values[prayer])
        # Events outside operating hours never open music or generate a notice.
        duration=p.get('day_durations',{}).get(day,{}).get(prayer,p.get('durations',{}).get(prayer,p.get('duration_minutes',5)))
        resume=min(end,instant+timedelta(minutes=duration+1))
        event=automation.get('scope','')+':'+day+':'+prayer
        if instant-timedelta(minutes=1)<=now<resume:pauses.append((resume,prayer))
        if start<=instant<end and max(start,instant-timedelta(minutes=3))<=now<instant-timedelta(minutes=1):warnings.append((event,prayer))
    if pauses:
        resume,prayer=max(pauses)
        return {**result,'phase':'prayer_pause','message':NAMES[prayer]+' ezan molası; devam '+resume.strftime('%H:%M'),'resume_at':resume.isoformat()}
    if warnings:result['warning']=warnings[0];result['message']=NAMES[warnings[0][1]]+' vaktine üç dakika anonsu'
    return result

class ProgramStore:
    def __init__(self,path,protector=None):
        self.path=Path(path);self.journal=DeliveryJournal(path,protector);self.lock=threading.RLock()
        self.position_journal=DeliveryJournal(self.path.with_suffix('.position.bin'),protector)
        self.media=self.path.with_suffix('.media');self.media.mkdir(parents=True,exist_ok=True)
    def get(self,key,default=None):return (self.position_journal if key=='intent' else self.journal).snapshot().get(key,default)
    def put(self,key,value):(self.position_journal if key=='intent' else self.journal).write(key,value)
    def media_path(self,kind,tid):
        return self.media/(kind+'-'+hashlib.sha256(tid.encode()).hexdigest()+'.audio')
    def cached(self,kind,tid):
        meta=self.get('media:'+kind+':'+tid);path=self.media_path(kind,tid)
        if not meta or not path.is_file() or path.stat().st_size!=meta.get('size'):return None
        h=hashlib.sha256()
        with path.open('rb') as f:
            for block in iter(lambda:f.read(65536),b''):h.update(block)
        return path if h.hexdigest()==meta.get('sha256') else None
    def keep(self,kind,tid,path,version=None):
        with self.lock:self._keep(kind,tid,path,version)
    def _keep(self,kind,tid,path,version):
        import shutil
        target=self.media_path(kind,tid)
        if target.exists() and self.get('media:'+kind+':'+tid,{}).get('version')==version and self.cached(kind,tid):return
        # Never delete existing files to make space; bound this new managed cache.
        old_size=target.stat().st_size if target.exists() else 0
        if sum(f.stat().st_size for f in self.media.iterdir() if f.is_file())-old_size+path.stat().st_size>2*1024**3:return
        temporary=target.with_suffix('.tmp');h=hashlib.sha256()
        with path.open('rb') as src,temporary.open('wb') as dst:
            for block in iter(lambda:src.read(65536),b''):h.update(block);dst.write(block)
            dst.flush();os.fsync(dst.fileno())
        temporary.replace(target)
        self.put('media:'+kind+':'+tid,{'sha256':h.hexdigest(),'size':target.stat().st_size,'suffix':path.suffix,'version':version})
    def claim(self,event):
        with self.lock:
            key='warn:'+event
            if self.get(key):return False
            self.put(key,{'phase':'claimed','at':datetime.now(timezone.utc).isoformat()})
            return True

class Controller:
    def __init__(self,stop,store,automation,client=None):
        self.stop,self.store,self.automation,self.client=stop,store,automation,client
        self.warning_thread=None;self.last_checkpoint=0;self.state={};self.lock=threading.RLock()
        intent=store.get('intent',{})
        self.resume_pending=bool(intent.get('track_id'))
        stop.manual_paused=bool(intent.get('manual_pause',False))
        stop.program_controller=self
        self.tick()
    def update(self,automation):
        with self.lock:self.automation=automation;self.tick()
    def checkpoint(self,force=False):
        if not force and time.monotonic()-self.last_checkpoint<1:return
        with self.stop.audio_lock:
            sample=self.stop.progress_snapshot()
            previous=self.store.get('intent',{})
            record={**previous,'manual_pause':self.stop.manual_paused}
            if sample.get('track_id') and sample.get('position_ms') is not None:
                record.update(track_id=sample['track_id'],position_ms=sample['position_ms'],duration_ms=sample['duration_ms'],scope=getattr(self.stop,'track_program_scope',self.automation.get('scope')),playlist_id=getattr(self.stop,'track_playlist_id',self.automation.get('playlist_id')))
            self.store.put('intent',record);self.last_checkpoint=time.monotonic()
    def restore(self,track):
        if not self.resume_pending:return 0
        intent=self.store.get('intent',{})
        if intent.get('scope')!=self.automation.get('scope') or intent.get('playlist_id')!=self.automation.get('playlist_id') or intent.get('track_id')!=track.get('id'):return 0
        return max(0,min(int(intent.get('position_ms',0)),int(intent.get('duration_ms',0))))
    def tick(self,now=None):
        with self.lock:
            state=evaluate(self.automation,now)
            self.stop.set_policy_pause(state['phase']!='open')
            if self.stop.manual_paused and state['phase']=='open':state['message']='Manuel Pause; otomatik devam kapalı'
            self.state=state
            warning=state.get('warning')
            if warning and not self.stop.paused and not self.stop.is_set():
                audio=self.automation.get('warning_audio')
                if audio and not self.store.get('warn:'+warning[0]) and self.store.cached('announcement',audio['id']) and self.store.claim(warning[0]):
                    self.warning_thread=threading.Thread(target=self.play_warning,args=(warning[0],audio),daemon=True);self.warning_thread.start()
                status=self.store.get('warn:'+warning[0])
                if status:state['message']+=' — '+{'claimed':'kaydedildi; başlangıç doğrulanmadı','started':'anons çalıyor','completed':'anons tamamlandı','interrupted':'anons kesildi','uncertain':'sonuç belirsiz; tekrar yok'}.get(status.get('phase'),'durum bekleniyor')
            self.checkpoint()
    def play_warning(self,event,audio):
        from playback import WindowsAudio
        engine=None
        try:
            path=self.store.cached('announcement',audio['id'])
            if not path or self.stop.paused or self.stop.is_set():return
            # begin_announcement registers files for cleanup; use a private temporary
            # copy so the persistent warning is never consumed by cleanup.
            import tempfile,shutil
            with tempfile.TemporaryDirectory(prefix='xras-program-warning-') as directory:
                suffix=self.store.get('media:announcement:'+audio['id'],{}).get('suffix','.mp3')
                if suffix not in ('.wav','.mp3','.m4a','.ogg','.aac'):suffix='.mp3'
                copy=Path(directory)/('warning'+suffix);shutil.copyfile(path,copy)
                with self.stop.audio_lock:
                    if self.stop.announcement_engine or self.stop.emergency_engine:return
                    engine=WindowsAudio()
                    if not self.stop.begin_announcement(engine,copy,program_warning=True):return
                self.store.put('warn:'+event,{'phase':'started'})
                deadline=time.monotonic()+120
                while not self.stop.is_set() and not self.stop.paused and engine.playing() and time.monotonic()<deadline:
                    self.stop.wait(.1)
                completed=not self.stop.is_set() and not self.stop.paused and self.stop.announcement_engine is engine and not engine.playing()
                self.stop.end_announcement(engine);engine=None
                self.store.put('warn:'+event,{'phase':'completed' if completed else 'interrupted'})
        except Exception:
            self.store.put('warn:'+event,{'phase':'uncertain'})
        finally:
            if engine is not None:self.stop.end_announcement(engine)
    def run(self,shutdown):
        while not self.stop.is_set() and not shutdown.is_set():
            try:self.tick()
            except Exception:
                self.state={'phase':'storage_error','message':'Program kaydı doğrulanamadı; müzik engellendi'}
                self.stop.set()
            shutdown.wait(.5)
        if self.warning_thread:self.warning_thread.join()

