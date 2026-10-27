import { useState } from 'react';
import { api,getList } from '../lib/api';
import { useAuth } from '../context/AuthContext';
import { errMsg } from './FormDialog';
import { Button } from './ui/button';
const prayers=[['fajr','İmsak'],['dhuhr','Öğle'],['asr','İkindi'],['maghrib','Akşam'],['isha','Yatsı']];
const today=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Istanbul'}).format(new Date());
export default function AutomationPanel(){
 const {isAdmin,customerId}=useAuth();
 const [opened,setOpened]=useState(false),[customers,setCustomers]=useState([]),[branches,setBranches]=useState([]),[announcements,setAnnouncements]=useState([]);
 const [customer,setCustomer]=useState(customerId||''),[branch,setBranch]=useState(''),[data,setData]=useState(null),[program,setProgram]=useState(null),[date,setDate]=useState(today),[times,setTimes]=useState({});
 const [busy,setBusy]=useState(false),[message,setMessage]=useState(''),[error,setError]=useState('');
 const scope={customer_id:customer,...(branch?{branch_id:branch}:{})};
 const action=async work=>{if(busy)return;setBusy(true);setError('');setMessage('');try{await work();}catch(e){setError(e.response?errMsg(e):e.message);}finally{setBusy(false);}};
 const load=async(cid=customer,bid=branch)=>{
  const response=await api.get('/automation',{params:{customer_id:cid,...(bid?{branch_id:bid}:{})}});
  setData(response.data);setProgram(response.data.program);setTimes(response.data.calendar?.days?.[date]||{});
 };
 const open=()=>action(async()=>{
  setOpened(true);
  const [b,a,c]=await Promise.all([getList('/branches'),getList('/announcements'),isAdmin?getList('/customers'):Promise.resolve({data:[]})]);
  setBranches(b.data);setAnnouncements(a.data);setCustomers(c.data);if(customer)await load();
 });
 const set=(key,value)=>setProgram(p=>({...p,[key]:value}));
 return <section className="bg-white text-slate-900 border rounded-xl p-4 space-y-3" data-testid="automation-panel">
  <Button variant="outline" disabled={busy} onClick={()=>opened?setOpened(false):open()}>Günlük Müzik ve Ezan Programı {opened?'gizle':'göster'}</Button>
  {opened&&<>
   <div className="flex flex-wrap gap-3">
    {isAdmin&&<label>Müşteri <select aria-label="Program müşterisi" disabled={busy} value={customer} onChange={e=>{const cid=e.target.value;setCustomer(cid);setBranch('');setData(null);setProgram(null);if(cid)action(()=>load(cid,''));}}><option value="">Müşteri seçin</option>{customers.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>}
    <label>Şube <select aria-label="Program şubesi" disabled={busy||!customer} value={branch} onChange={e=>{const bid=e.target.value;setBranch(bid);action(()=>load(customer,bid));}}><option value="">Müşteri varsayılanı (tüm şubeler)</option>{branches.filter(b=>b.customer_id===customer).map(b=><option key={b.id} value={b.id}>{b.name}</option>)}</select></label>
   </div>
   {program&&<fieldset disabled={busy} className="space-y-3">
    <p className="text-sm">Saat dilimi: Türkiye (UTC+03:00). {data?.inherited?'Şube müşteri varsayılanını kullanıyor; Kaydet bu şubeye özel ayar oluşturur.':''}</p>
    <p className="text-xs">Program ve çevrimdışı ezan molası 0.14.2 veya uyumlu Player gerektirir. İlk çevrimiçi bağlantıda vakitler, hazır anons ve kullanılacak müzikler önbelleğe alınmalıdır; bilinmeyen vakitler uydurulmaz.</p>
    <label className="block"><input type="checkbox" checked={program.enabled} onChange={e=>set('enabled',e.target.checked)}/> Müzik programı aktif</label>
    <div className="flex flex-wrap gap-4"><label>Her gün başlangıç <input aria-label="Program başlangıcı" type="time" value={program.start} onChange={e=>set('start',e.target.value)}/></label><label>Her gün kapanış <input aria-label="Program kapanışı" type="time" value={program.end} onChange={e=>set('end',e.target.value)}/></label></div>
    <label className="block"><input type="checkbox" checked={program.prayer_enabled} onChange={e=>set('prayer_enabled',e.target.checked)}/> Ezan molaları ve üç dakika anonsu</label>
    <label className="block">Vakit kaynağı <select aria-label="Vakit kaynağı" value={program.provider} onChange={e=>set('provider',e.target.value)}><option value="diyanet">Diyanet resmî tablosu</option><option value="aladhan">Aladhan hesaplanmış vakitler (resmî doğrulama yok)</option><option value="manual">Elle girilen vakitler (resmî doğrulama yok)</option></select></label>
    {program.provider==='diyanet'&&<label className="block">Diyanet il/ilçe kodu <input aria-label="Diyanet yerleşim kodu" value={program.location_id} placeholder="Örn. 9541 = İstanbul; resmî sayfa URL'sindeki kod" onChange={e=>set('location_id',e.target.value)}/></label>}
    {program.provider==='aladhan'&&<div className="flex flex-wrap gap-3"><label>Enlem <input aria-label="Vakit enlemi" type="number" step="any" value={program.latitude} onChange={e=>set('latitude',Number(e.target.value))}/></label><label>Boylam <input aria-label="Vakit boylamı" type="number" step="any" value={program.longitude} onChange={e=>set('longitude',Number(e.target.value))}/></label><label>Hesaplama yöntemi <input aria-label="Vakit hesaplama yöntemi" type="number" min="0" max="23" value={program.method} onChange={e=>set('method',Number(e.target.value))}/></label><p className="text-xs">Yöntem 13 Türkiye/Diyanet açılarını kullanan hesaplamadır; kesin resmî Diyanet vakti olarak doğrulanmaz.</p></div>}
    <label className="block">Hazırlanmış üç dakika anonsu <select aria-label="Ezan öncesi anons" value={program.warning_announcement_id||''} onChange={e=>set('warning_announcement_id',e.target.value||null)}><option value="">Anons seçilmedi (ses çalınmaz; mola uygulanır)</option>{announcements.filter(a=>a.customer_id===customer&&a.has_file).map(a=><option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
    <p className="text-xs">Örnek: “Değerli müşterilerimiz, ezan vaktine üç dakika kalmıştır.” Hazır ses dosyasını Anonslar ekranından yükleyin. Anons sırasında müzik kısılır; sonra önceki ses niyeti geri yüklenir.</p>
    <div className="flex flex-wrap gap-3"><label>Varsayılan tahmini ezan süresi (dk) <input aria-label="Tahmini ezan süresi" type="number" min="1" max="30" value={program.duration_minutes} onChange={e=>set('duration_minutes',Number(e.target.value))}/></label><label>Çevrimdışı yetki (gün, 1–30) <input aria-label="Çevrimdışı program süresi" type="number" min="1" max="30" value={program.offline_days} onChange={e=>set('offline_days',Number(e.target.value))}/></label></div>
    <p className="text-xs">Müzik ezandan 1 dakika önce durur; tahmini süre + 1 dakika sonra aynı konumdan sürer. 13:00 / 5 dk örneği: 12:59–13:06. Kapanış ve manuel Pause önceliklidir. Tahmini süre gerçek ezan yayınını ölçmez.</p>
    <label className="block">Gün <input aria-label="Vakit günü" type="date" value={date} onChange={e=>{setDate(e.target.value);setTimes(data?.calendar?.days?.[e.target.value]||{});}}/></label>
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">{prayers.map(([key,label])=><div key={key} className="border p-2 rounded"><label>{label} <input aria-label={label+' vakti'} type="time" disabled={program.provider!=='manual'} value={times[key]||''} onChange={e=>setTimes(t=>({...t,[key]:e.target.value}))}/></label><label className="block text-xs">Bu gün tahmini süre (dk)<input aria-label={label+' tahmini süresi'} type="number" min="1" max="30" value={program.day_durations?.[date]?.[key]??program.durations?.[key]??program.duration_minutes} onChange={e=>setProgram(p=>({...p,day_durations:{...p.day_durations,[date]:{...p.day_durations?.[date],[key]:Number(e.target.value)}}}))}/></label></div>)}</div>
    <p role="status" data-testid="prayer-source" className="text-sm">{data?.calendar?.source||'Vakit takvimi yok'} {data?.calendar?.official_verified?'— resmî kaynaktan alınmıştır':'— resmî Diyanet doğrulaması yok'}</p>
    <div className="flex flex-wrap gap-2"><Button onClick={()=>action(async()=>{await api.put('/automation',{...scope,program});await load();setMessage('Program kaydedildi. Player bağlantıda ayarları alır ve yerel önbelleğe kaydeder.');})}>Programı Kaydet</Button><Button variant="outline" onClick={()=>action(async()=>{const r=await api.post('/automation/refresh',{...scope,program});setData(r.data);setTimes(r.data.calendar?.days?.[date]||{});})}>Kayıtlı Kaynaktan Vakitleri Yenile</Button>{program.provider==='manual'&&<Button variant="outline" onClick={()=>action(async()=>{await api.put('/automation/calendar',{...scope,days:{[date]:times}});await load();setMessage('Günlük vakitler kaydedildi; resmî doğrulama yok.');})}>Bu Günün Vakitlerini Kaydet</Button>}</div>
   </fieldset>}
  </>}
  {message&&<p role="status" className="text-sm text-emerald-700">{message}</p>}{error&&<p role="alert" className="text-sm text-rose-700">{error}</p>}
 </section>;
}
