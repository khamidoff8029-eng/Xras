import { useState } from "react";
import { usePolling } from "../hooks/usePolling";
import { OperationAlerts, AuditHistory } from "../components/OperationsPanel";
import NowPlaying from "../components/NowPlaying";
import { api, getList } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Link, useOutletContext } from "react-router-dom";
import { MonitorSpeaker, Music2, Megaphone, WifiOff, CalendarDays, Building2, Search, ChevronLeft, ChevronRight } from "lucide-react";

function lastSeen(value) {
  const age = (Date.now() - Date.parse(value)) / 60000;
  if (!Number.isFinite(age)) return "Bildirilmedi";
  if (age < 1) return "Az önce";
  return age < 60 ? `${Math.floor(age)} dk önce` : `${Math.floor(age / 60)} saat önce`;
}

export default function Dashboard() {
  const { customerId, isAdmin, user, token } = useAuth();
  const operation = usePolling(async signal => (await api.get("/operations/status", { signal })).data, token);
  const { dashboardSearch = "" } = useOutletContext() || {};
  const [selectedId, setSelectedId] = useState("");
  const [branch, setBranch] = useState("");
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const poll = usePolling(async signal => {
    if (!isAdmin && !customerId) return { summary: {}, devices: [] };
    const params = customerId ? { customer_id: customerId } : {};
    const [summary, devices] = await Promise.all([
      api.get("/dashboard/summary", { params, signal }), getList("/devices", { params, signal }),
    ]);
    return { summary: summary.data, devices: devices.data };
  }, JSON.stringify([user?.id, customerId, isAdmin, token]), 10000);
  const summary = poll.data?.summary;
  const devices = (poll.data?.devices || []).filter(d => isAdmin || (customerId && d.customer_id === customerId));
  const selected = devices.find(d => d.id === selectedId) || devices[0];
  const branches = [...new Map(devices.filter(d => d.branch_id).map(d => [d.branch_id, d.branch_name || "Şube adı bildirilmedi"])).entries()];
  const query = [dashboardSearch, search].filter(Boolean);
  const filtered = devices.filter(d => (!branch || d.branch_id === branch) && (!status || d.status === status) && query.every(term => [d.name, d.branch_name, d.current_track_title].some(v => v?.toLocaleLowerCase("tr").includes(term.toLocaleLowerCase("tr")))));
  const pages = Math.max(1, Math.ceil(filtered.length / 8));
  const currentPage = Math.min(page, pages - 1);
  const metrics = [
    { label: "Aktif Cihazlar", value: summary?.online_devices ?? "—", Icon: MonitorSpeaker, tone: "green", id: "metric-online-devices", detail: "Çevrimiçi cihazlar" },
    { label: "Şu Anda Çalan", value: selected?.current_track_title || "Parça bildirilmedi", Icon: Music2, tone: "purple", id: "metric-now-playing", detail: selected?.active_playlist_name || "Seçili cihazın son bildirimi" },
    { label: "Planlanan Anonslar", value: summary?.scheduled_announcements ?? "—", Icon: Megaphone, tone: "gold", id: "metric-scheduled-announcements", detail: "Planlanmış anons sayısı" },
    { label: "Çevrimdışı Cihazlar", value: summary?.offline_devices ?? "—", Icon: WifiOff, tone: "red", id: "metric-offline-devices", detail: "Bağlantısı olmayan cihazlar" },
  ];
  const changeFilter = (setter, value) => { setter(value); setPage(0); };
  return <div className="xras-dashboard space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><h1 className="font-display text-2xl font-bold">Merhaba {user?.name?.split(" ")[0]},</h1><p className="text-sm text-neutral-400 mt-1">Şubelerinizin müzik ve cihaz durumunu tek yerden takip edin.</p></div>
      <div className="bg-white text-slate-800 rounded-xl px-4 py-3 flex items-center gap-3 text-xs"><CalendarDays size={17} />{new Intl.DateTimeFormat("tr-TR", { dateStyle: "full" }).format(new Date())}</div>
    </div>
    <p data-testid="dashboard-health" className="text-xs">{operation.error || poll.error ? "Bağlantı hatası" : !operation.data ? "Kontrol ediliyor" : operation.data.health?.status === "ready" ? "Sistem hazır" : "Servis sorunu"}</p>
    <OperationAlerts operation={operation.data} />
    <AuditHistory />
    {poll.error && <p role="alert" className="text-amber-300 text-sm">{poll.error}</p>}
    <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
      {metrics.map(({ label, value, Icon, tone, id, detail }) => <section key={id} data-testid={id} className="reference-metric bg-white rounded-xl p-4 text-slate-900 flex gap-3 min-w-0">
        <div className={`metric-icon metric-${tone}`}><Icon size={25} strokeWidth={1.7} /></div>
        <div className="min-w-0 flex-1"><h2 className="text-xs text-slate-600">{label}</h2><div className={`font-display font-bold mt-2 truncate ${id === "metric-now-playing" ? "text-lg" : "text-3xl"}`}>{value}</div><p className="text-[11px] text-slate-500 mt-1 truncate">{detail}</p></div>
      </section>)}
    </div>
    <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_320px] gap-3 items-start" data-testid="dashboard-columns">
      <section className="bg-white text-slate-900 rounded-xl min-w-0 p-4" data-testid="device-status-card">
        <div className="flex flex-wrap justify-between items-center gap-3 mb-4">
          <div><h2 className="font-display text-lg font-semibold">Cihaz Durumu</h2><p className="text-xs text-slate-500 mt-1">Tüm şubelerinizdeki cihazların anlık durumu</p></div>
          <div className="flex flex-wrap gap-2">
            <select aria-label="Şube filtresi" className="reference-filter" value={branch} onChange={e => changeFilter(setBranch, e.target.value)}><option value="">Tüm Şubeler</option>{branches.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select>
            <select aria-label="Durum filtresi" className="reference-filter" value={status} onChange={e => changeFilter(setStatus, e.target.value)}><option value="">Tüm Durumlar</option><option value="online">Çevrimiçi</option><option value="offline">Çevrimdışı</option></select>
            <label className="relative"><Search size={14} className="absolute left-2 top-3 text-slate-400" /><input aria-label="Cihaz ara" className="reference-filter pl-7 w-32" placeholder="Cihaz ara" value={search} onChange={e => changeFilter(setSearch, e.target.value)} /></label>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs whitespace-nowrap reference-device-table">
            <thead><tr>{["Cihaz Adı", "Şube", "Şu Anda Çalan", "Durum", "Ses", "Son Bağlantı"].map(v => <th key={v} className="text-left font-medium text-slate-600 bg-slate-50 px-3 py-3">{v}</th>)}</tr></thead>
            <tbody>{filtered.slice(currentPage * 8, currentPage * 8 + 8).map(d => {
              const volume = Number.isInteger(d.reported_volume) ? d.reported_volume : d.volume;
              return <tr key={d.id} data-testid={`dashboard-device-row-${d.id}`} className={selected?.id === d.id ? "bg-[#C5A059]/5" : ""}>
                <td><button className="flex items-center gap-2 text-left hover:text-[#8b6f2f]" aria-pressed={selected?.id === d.id} onClick={() => setSelectedId(d.id)}><MonitorSpeaker size={19} className="text-slate-500" /><span className="max-w-[130px] truncate">{d.name}</span></button></td>
                <td className="max-w-[140px] truncate">{d.branch_name || "—"}</td><td className="max-w-[160px] truncate">{d.current_track_title || "—"}</td>
                <td><span className={`inline-flex items-center gap-1.5 ${d.status === "online" ? "text-emerald-600" : "text-rose-600"}`}><span className="w-2 h-2 rounded-full bg-current" />{d.status === "online" ? "Aktif" : "Çevrimdışı"}</span></td>
                <td><div className="flex items-center gap-2"><div className="w-12 h-1.5 rounded-full bg-slate-200 overflow-hidden"><div className="h-full bg-lime-500 rounded-full" style={{ width: `${Number.isInteger(volume) ? Math.max(0, Math.min(100, volume)) : 0}%` }} /></div><span>{Number.isInteger(volume) ? `%${volume}` : "—"}</span></div></td>
                <td className="text-slate-500">{lastSeen(d.last_seen)}</td>
              </tr>;
            })}</tbody>
          </table>
        </div>
        {!filtered.length && <p className="text-sm text-slate-500 py-10 text-center">{poll.data ? "Bu filtrelere uygun cihaz yok." : "Cihazlar yükleniyor…"}</p>}
        <div className="flex flex-wrap items-center justify-between gap-3 pt-5 text-xs text-slate-500"><span>{filtered.length} cihaz listeleniyor</span><div className="flex items-center gap-2"><button aria-label="Önceki sayfa" disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)} className="reference-page disabled:opacity-30"><ChevronLeft size={15} /></button><span className="reference-page bg-[#F5D35A] text-black">{currentPage + 1}</span><span>/ {pages}</span><button aria-label="Sonraki sayfa" disabled={currentPage + 1 >= pages} onClick={() => setPage(currentPage + 1)} className="reference-page disabled:opacity-30"><ChevronRight size={15} /></button></div></div>
        <Link data-testid="devices-view-all-btn" to="/cihazlar" className="inline-block text-xs text-[#8b6f2f] mt-4">Cihaz yönetimine git →</Link>
      </section>
      <aside className="space-y-3 min-w-0">
        <NowPlaying devices={devices} stale={!!poll.error || !poll.data} refresh={poll.refresh} selectedDeviceId={selected?.id} onSelectDevice={setSelectedId} />
        <section className="bg-white rounded-xl text-slate-900 p-4"><h2 className="font-display font-semibold mb-3">Hızlı İşlemler</h2><div className="grid grid-cols-2 gap-2">{[["/muzik", "Müzik Ekle", "Müzik kütüphanesi", Music2, "green"], ["/anonslar", "Anons Oluştur", "Anons yönetimi", Megaphone, "purple"], ["/zamanlama", "Zamanlama Yap", "Müzik / anons planla", CalendarDays, "blue"], ["/subeler", "Şube Yönet", "Şube düzenle", Building2, "gold"]].map(([to, label, hint, Icon, tone]) => <Link key={to} to={to} className="reference-quick-action"><span className={`metric-icon metric-${tone}`}><Icon size={19} /></span><span><span className="block text-[11px] font-medium">{label}</span><span className="block text-[9px] text-slate-500 mt-1">{hint}</span></span></Link>)}</div></section>
        <section className="bg-white rounded-xl text-slate-900 p-4"><h2 className="font-display font-semibold mb-4">Genel Özet</h2><div className="grid grid-cols-3 divide-x divide-slate-100 text-center">{[[summary?.active_playlists, "Çalma Listesi", Music2], [summary?.scheduled_announcements, "Planlı Anons", Megaphone], [summary?.total_branches, "Şube", Building2]].map(([value, label, Icon]) => <div key={label}><Icon size={16} className="text-[#B38F46] mx-auto mb-2" /><strong className="text-lg">{value ?? "—"}</strong><span className="block text-[9px] text-slate-500 mt-1">{label}</span></div>)}</div></section>
      </aside>
    </div>
  </div>;
}
