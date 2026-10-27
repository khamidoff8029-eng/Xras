"""Tenant-scoped business hours and explicitly sourced prayer calendars."""
from datetime import datetime, timezone, timedelta
from html.parser import HTMLParser
import hashlib,json,re,asyncio
from html import unescape
from typing import Optional, Literal
import requests
import http.client,ssl
from urllib.parse import urljoin,urlsplit,urlencode
from fastapi import Depends, HTTPException
from pydantic import BaseModel,Field,ConfigDict,field_validator,model_validator
from starlette.concurrency import run_in_threadpool

TR=timezone(timedelta(hours=3))
PRAYERS=('fajr','dhuhr','asr','maghrib','isha')
MONTHS=('ocak','şubat','mart','nisan','mayıs','haziran','temmuz','ağustos','eylül','ekim','kasım','aralık')
_locks={}
def age_seconds(record,field):
    try:return (datetime.now(timezone.utc)-datetime.fromisoformat(record[field])).total_seconds()
    except (KeyError,TypeError,ValueError):return float('inf')

class Program(BaseModel):
    model_config=ConfigDict(extra='forbid')
    enabled: bool=True
    start: str='09:00'
    end: str='21:35'
    prayer_enabled: bool=False
    provider: Literal['diyanet','aladhan','manual']='diyanet'
    location_id: str=Field(default='',max_length=12,pattern=r'^\d*$')
    latitude: float=Field(default=41.0082,ge=-90,le=90)
    longitude: float=Field(default=28.9784,ge=-180,le=180)
    method: int=Field(default=13,ge=0,le=23)
    duration_minutes: int=Field(default=5,ge=1,le=30)
    durations: dict[str,int]=Field(default_factory=dict,max_length=5)
    day_durations: dict[str,dict[str,int]]=Field(default_factory=dict,max_length=400)
    warning_announcement_id: Optional[str]=Field(default=None,max_length=64)
    offline_days: int=Field(default=7,ge=1,le=30)
    @field_validator('start','end')
    @classmethod
    def clock(cls,v):
        if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',v):raise ValueError('Saat HH:MM olmalı')
        return v
    @model_validator(mode='after')
    def validate_program(self):
        if self.start>=self.end:raise ValueError('Başlangıç kapanıştan önce olmalı')
        if any(k not in PRAYERS or type(v)!=int or not 1<=v<=30 for k,v in self.durations.items()):raise ValueError('Geçersiz ezan süresi')
        for day,values in self.day_durations.items():
            datetime.strptime(day,'%Y-%m-%d')
            if any(k not in PRAYERS or type(v)!=int or not 1<=v<=30 for k,v in values.items()):raise ValueError('Geçersiz günlük ezan süresi')
        if self.prayer_enabled and self.provider=='diyanet' and not self.location_id:raise ValueError('Diyanet yerleşim kodu gerekli')
        return self

class ProgramWrite(BaseModel):
    model_config=ConfigDict(extra='forbid')
    customer_id: Optional[str]=None
    branch_id: Optional[str]=None
    program: Program

class CalendarWrite(BaseModel):
    model_config=ConfigDict(extra='forbid')
    customer_id: Optional[str]=None
    branch_id: Optional[str]=None
    days: dict[str,dict[str,str]]=Field(max_length=400)

def validate_days(days):
    result={}
    for day,values in days.items():
        datetime.strptime(day,'%Y-%m-%d')
        if set(values)!=set(PRAYERS):raise ValueError('Beş namaz vakti gerekli; güneş ezan vakti değildir')
        if any(not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',v) for v in values.values()):raise ValueError('Vakit HH:MM olmalı')
        if list(values[p] for p in PRAYERS)!=sorted(values[p] for p in PRAYERS):raise ValueError('Vakit sırası geçersiz')
        result[day]={p:values[p] for p in PRAYERS}
    return result

class TableParser(HTMLParser):
    def __init__(self):super().__init__();self.rows=[];self.row=None;self.cell=None
    def handle_starttag(self,tag,attrs):
        if tag=='tr':self.row=[]
        if tag=='td' and self.row is not None:self.cell=[]
    def handle_data(self,data):
        if self.cell is not None:self.cell.append(data)
    def handle_endtag(self,tag):
        if tag=='td' and self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split()));self.cell=None
        if tag=='tr' and self.row:
            self.rows.append(self.row);self.row=None

def parse_diyanet(html):
    parser=TableParser();parser.feed(html);days={}
    for row in parser.rows:
        if len(row)<8:continue
        match=re.match(r'(\d{1,2})\s+(\S+)\s+(\d{4})',row[0])
        if match:
            month=match[2].lower().replace('i̇','i')
            if month not in MONTHS:continue
            day='%s-%02d-%02d'%(match[3],MONTHS.index(month)+1,int(match[1]))
        else:
            match=re.match(r'(\d{2})[./](\d{2})[./](\d{4})',row[0])
            if not match:continue
            day='%s-%s-%s'%(match[3],match[2],match[1])
        times=[re.search(r'\b\d{2}:\d{2}\b',cell) for cell in row[2:8]]
        if not all(times):continue
        values=[m[0] for m in times]
        entry=dict(zip(PRAYERS,[values[0],*values[2:]]))
        if day in days and days[day]!=entry:raise ValueError('Resmî tabloda çelişkili vakitler')
        days[day]=entry
    if not days:raise ValueError('Resmî vakit tablosu doğrulanamadı')
    return validate_days(days)

def bounded_get(url,**kwargs):
    params=kwargs.get('params')
    for _ in range(3):
        parts=urlsplit(url)
        if parts.scheme!='https' or parts.hostname not in ('namazvakitleri.diyanet.gov.tr','api.aladhan.com') or parts.username or parts.password:raise ValueError('Geçersiz vakit kaynağı')
        connection=http.client.HTTPSConnection(parts.hostname,timeout=10,context=ssl.create_default_context(cafile=requests.certs.where()))
        try:
            path=parts.path+('?' + urlencode(params) if params else '')
            connection.request('GET',path,headers={'User-Agent':'XRAS-Schedule/0.14.2','Accept':'*/*'})
            response=connection.getresponse()
            if response.status in (301,302,307,308):
                target=urljoin(url,response.getheader('Location',''));new=urlsplit(target)
                if new.scheme!='https' or new.netloc!=parts.netloc or new.username or new.password or not new.path.startswith(parts.path.rstrip('/')+'/'):raise ValueError('Güvensiz kaynak yönlendirmesi')
                url=target;continue
            if response.status!=200:raise ValueError('Vakit kaynağı yanıtı geçersiz')
            body=response.read(2*1024*1024+1)
            if len(body)>2*1024*1024:raise ValueError('Vakit yanıtı çok büyük')
            return body
        finally:connection.close()
    raise ValueError('Vakit kaynağı çok fazla yönlendirdi')

def fetch_calendar(program):
    if program.provider=='diyanet':
        url='https://namazvakitleri.diyanet.gov.tr/tr-TR/'+program.location_id
        # The official site accepts the numeric location path without a slug.
        body=bounded_get(url)
        days=parse_diyanet(body.decode('utf-8-sig'))
        title=re.search(r'<title[^>]*>(.*?)</title>',body.decode('utf-8-sig'),re.I|re.S)
        label='Diyanet resmî web tablosu — '+(unescape(re.sub('<[^>]+>','',title[1])).strip()[:160] if title else 'yerleşim '+program.location_id);verified=True
    elif program.provider=='aladhan':
        now=datetime.now(TR);url='https://api.aladhan.com/v1/calendar/%d/%d'%(now.year,now.month)
        data=json.loads(bounded_get(url,params={'latitude':program.latitude,'longitude':program.longitude,'method':program.method,'timezonestring':'Europe/Istanbul'}))
        days={}
        for row in data['data']:
            if row.get('meta',{}).get('method',{}).get('id')!=program.method or row.get('meta',{}).get('timezone')!='Europe/Istanbul':raise ValueError('Hesaplama yöntemi/saat dilimi eşleşmedi')
            day=datetime.strptime(row['date']['gregorian']['date'],'%d-%m-%Y').date().isoformat()
            days[day]={p:row['timings'][key][:5] for p,key in zip(PRAYERS,('Fajr','Dhuhr','Asr','Maghrib','Isha'))}
        days=validate_days(days);label='Aladhan hesaplanmış vakitler (yöntem %d); resmî Diyanet doğrulaması yok'%program.method;verified=False
    else:raise ValueError('Elle girilen takvim için tarih/vakitleri kaydedin')
    return {'days':days,'source':label,'official_verified':verified,'url':url,'fetched_at':datetime.now(timezone.utc).isoformat()}

def calendar_key(cid,bid,program):
    # Sharing a customer calendar across inheriting branches reduces provider load.
    fields={'provider':program.provider}
    if program.provider=='diyanet':fields['location_id']=program.location_id
    elif program.provider=='aladhan':fields.update({k:getattr(program,k) for k in ('latitude','longitude','method')})
    else:fields['branch_id']=bid
    return hashlib.sha256(json.dumps([cid,fields],sort_keys=True).encode()).hexdigest()

async def effective(api,device,refresh=False):
    db=api['scoped_db']();cid=device['customer_id'];bid=device.get('branch_id')
    customer=await db.customers.find_one({'id':cid},{'_id':0,'music_program':1}) or {}
    branch=await db.branches.find_one({'id':bid,'customer_id':cid},{'_id':0,'music_program':1}) if bid else None
    raw=(branch or {}).get('music_program') or customer.get('music_program') or {}
    program=Program.model_validate(raw)
    key=calendar_key(cid,bid,program);calendar=await db.automation_calendars.find_one({'_id':key,'customer_id':cid},{'_id':0})
    if program.provider=='manual' and bid:
        parent=await db.automation_calendars.find_one({'_id':calendar_key(cid,None,program),'customer_id':cid},{'_id':0})
        if parent:calendar={**parent,**(calendar or {}),'days':{**parent.get('days',{}),**(calendar or {}).get('days',{})}}
    if program.prayer_enabled and program.provider!='manual':
        age=age_seconds(calendar,'fetched_at');attempt=age_seconds(calendar,'attempt_at')
        if (refresh and attempt>=60) or (age>=86400 and attempt>=300):
            if len(_locks)>500:_locks.clear()
            lock=_locks.setdefault(key,asyncio.Lock())
            async with lock:
                cached=await db.automation_calendars.find_one({'_id':key,'customer_id':cid},{'_id':0})
                age=age_seconds(cached,'fetched_at');attempt=age_seconds(cached,'attempt_at')
                if (refresh and attempt>=60) or (age>=86400 and attempt>=300):
                    attempted=datetime.now(timezone.utc).isoformat()
                    async def save(fields):
                        async def write():
                            await db.automation_calendars.update_one({'_id':key},{'$set':{'customer_id':cid,**fields,'attempt_at':attempted}},upsert=True)
                        await api['customer_write'](cid,write)
                    try:
                        calendar=await run_in_threadpool(fetch_calendar,program)
                        await save(calendar)
                    except Exception:
                        calendar=cached or {'days':{},'source':'Vakit kaynağı alınamadı; doğrulanmış veri yok','official_verified':False}
                        try:await save(calendar)
                        except Exception:pass
                else:calendar=cached
    warning=None
    if program.warning_announcement_id:
        ann=await db.announcements.find_one({'id':program.warning_announcement_id,'customer_id':cid,'active':True,'has_file':True},{'_id':0})
        if ann and api['broadcast_engine'].targets_match(ann,device):
            warning={'id':ann['id'],'stream_url':'/api/audio/announcement/'+ann['id'],'has_file':True}
    return {'program':program.model_dump(),'calendar':calendar or {'days':{},'source':'Henüz vakit takvimi yok','official_verified':False},
            'warning_audio':warning,'scope':cid+':'+(bid or ''),
            'offline_valid_until':(datetime.now(timezone.utc)+timedelta(days=program.offline_days)).isoformat()}

def install(api,router):
    async def scoped_resource(collection,rid,user):
        try:return await api['get_tenant_doc'](collection,rid,user)
        except HTTPException as exc:
            if exc.status_code in (403,404):
                # Same denial for unknown and foreign IDs; no existence oracle.
                raise HTTPException(403,'Bu program kaynağına erişim yetkiniz yok') from None
            raise
    async def scope(user,cid,bid):
        cid=api['resolve_customer_id'](user,cid)
        await api['require_customer'](cid)
        if bid:
            branch=await scoped_resource('branches',bid,user)
            if branch['customer_id']!=cid:raise HTTPException(403,'Şube müşterisi eşleşmedi')
        return cid
    @router.get('/automation')
    async def get_program(customer_id:Optional[str]=None,branch_id:Optional[str]=None,user:dict=Depends(api['get_current_user'])):
        cid=await scope(user,customer_id,branch_id)
        data=await effective(api,{'customer_id':cid,'branch_id':branch_id})
        branch=await api['scoped_db']().branches.find_one({'id':branch_id,'customer_id':cid}) if branch_id else None
        data['inherited']=bool(branch_id and not (branch or {}).get('music_program'))
        return data
    @router.put('/automation')
    async def put_program(body:ProgramWrite,user:dict=Depends(api['get_current_user'])):
        cid=await scope(user,body.customer_id,body.branch_id)
        if body.program.warning_announcement_id:
            ann=await scoped_resource('announcements',body.program.warning_announcement_id,user)
            if ann['customer_id']!=cid or not ann.get('has_file'):raise HTTPException(422,'Hazır ses dosyası olan müşteri anonsu seçin')
        async def write():
            if body.branch_id:
                await api['get_tenant_doc']('branches',body.branch_id,user)
            await api['scoped_db']()['branches' if body.branch_id else 'customers'].update_one(
                {'id':body.branch_id or cid,**({'customer_id':cid} if body.branch_id else {})},{'$set':{'music_program':body.program.model_dump()}})
        await api['customer_write'](cid,write)
        return {'ok':True}
    @router.post('/automation/refresh')
    async def refresh_program(body:ProgramWrite,user:dict=Depends(api['get_current_user'])):
        cid=await scope(user,body.customer_id,body.branch_id)
        return await effective(api,{'customer_id':cid,'branch_id':body.branch_id},True)
    @router.put('/automation/calendar')
    async def manual_calendar(body:CalendarWrite,user:dict=Depends(api['get_current_user'])):
        cid=await scope(user,body.customer_id,body.branch_id)
        try:days=validate_days(body.days)
        except (ValueError,TypeError):raise HTTPException(422,'Geçersiz günlük namaz vakitleri') from None
        data=await effective(api,{'customer_id':cid,'branch_id':body.branch_id})
        program=Program.model_validate(data['program'])
        if program.provider!='manual':raise HTTPException(409,'Önce elle girilen kaynak seçin')
        record={'days':days,'source':'Kullanıcının girdiği vakitler; resmî doğrulama yok','official_verified':False,'fetched_at':datetime.now(timezone.utc).isoformat()}
        fields={k:v for k,v in record.items() if k!='days'}
        fields.update({'days.'+day:values for day,values in days.items()})
        async def write():
            if body.branch_id:await api['get_tenant_doc']('branches',body.branch_id,user)
            await api['scoped_db']().automation_calendars.update_one({'_id':calendar_key(cid,body.branch_id,program)},{'$set':{'customer_id':cid,**fields}},upsert=True)
        await api['customer_write'](cid,write)
        return {'ok':True}
    api.update(automation_effective=lambda device:effective(api,device))
