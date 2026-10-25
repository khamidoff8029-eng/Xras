import MusicControl from "../components/MusicControl";
import { usePolling } from "../hooks/usePolling";
import { useEffect, useState } from "react";
import { api, getList } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Card } from "../components/ui/card";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../components/ui/table";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../components/ui/dialog";
import { Search, RefreshCw, Volume2, Wifi, WifiOff, Pencil, Trash2, Plus, KeyRound, Copy } from "lucide-react";
import { toast } from "sonner";
import { FormDialog, ConfirmDelete, errMsg } from "../components/FormDialog";

const textValue = (value) => typeof value === "string" ? value : "";
const fmtSeen = (iso) => (typeof iso === "string" && Number.isFinite(Date.parse(iso)) ? new Date(iso).toLocaleString("tr-TR", { dateStyle: "short", timeStyle: "short" }) : "—");

export default function Devices() {
  const { isAdmin, customerId, token } = useAuth();
  const [customers, setCustomers] = useState([]);
  const [devices, setDevices] = useState([]);
  const [branches, setBranches] = useState([]);
  const [playlists, setPlaylists] = useState([]);
  const [q, setQ] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [dlg, setDlg] = useState({ open: false, mode: "create", data: {} });
  const [newKey, setNewKey] = useState(null);
  const [emergencyDlg, setEmergencyDlg] = useState({ open: false, data: {} });

  const live = usePolling(async (signal) => (await getList("/devices", { signal })).data, token, 10000);
  const load = live.refresh;
  useEffect(() => { if (live.data) setDevices(live.data); }, [live.data]);
  useEffect(() => {
    getList("/branches").then((r) => setBranches(r.data)).catch((e) => toast.error(errMsg(e)));
    getList("/playlists").then((r) => setPlaylists(r.data)).catch((e) => toast.error(errMsg(e)));
    if (isAdmin) getList("/customers").then((r) => setCustomers(r.data)).catch((e) => toast.error(errMsg(e)));
  }, [isAdmin]);
  const openEmergency = async (device) => {
    try {
      const response = await api.get(`/devices/${device.id}/emergency`);
      setEmergencyDlg({ open: true, data: { ...response.data, id: device.id, name: device.name } });
    } catch (error) { toast.error(errMsg(error)); }
  };

  const filtered = devices.filter((d) => {
    if (statusFilter !== "all" && d.status !== statusFilter) return false;
    if (!q) return true;
    const t = q.toLowerCase();
    return (
      d.name.toLowerCase().includes(t) ||
      (d.device_uid || "").toLowerCase().includes(t) ||
      textValue(d.ip).toLowerCase().includes(t) ||
      (d.branch_name || "").toLowerCase().includes(t)
    );
  });

  const submit = async (form) => {
    if (dlg.mode === "create") {
      const branch = branches.find((b) => b.id === form.branch_id);
      const cid = form.customer_id || branch?.customer_id;
      if (isAdmin && !cid) {
        throw new Error("Lütfen müşterisi belirli bir şube seçin.");
      }
      const res = await api.post("/devices", {
        ...(isAdmin ? { customer_id: cid } : {}),
        name: form.name,
        branch_id: form.branch_id || null,
        volume: form.volume ?? 50,
        activated: !!form.activated,
      });
      toast.success("Cihaz oluşturuldu");
      setNewKey({ name: res.data.name, api_key: res.data.api_key });
    } else {
      await api.patch(`/devices/${dlg.data.id}`, {
        name: form.name,
        branch_id: form.branch_id || null,
        volume: form.volume,
        activated: !!form.activated,
        current_playlist_id: form.current_playlist_id || null,
      });
      toast.success("Cihaz güncellendi");
    }
    load();
  };

  const rotateKey = async (d) => {
    try {
      const res = await api.post(`/devices/${d.id}/rotate-key`);
      setNewKey({ name: d.name, api_key: res.data.api_key });
      toast.success("Yeni cihaz anahtarı üretildi");
    } catch (e) {
      toast.error(errMsg(e));
    }
  };

  const remove = async (d) => {
    try {
      await api.delete(`/devices/${d.id}`);
      toast.success(`${d.name} silindi`);
      load();
    } catch (e) {
      toast.error(errMsg(e));
    }
  };

  const fields = (form) => {
    const cid = isAdmin ? (dlg.mode === "edit" ? dlg.data.customer_id : form.customer_id) : customerId;
    return [
    ...(isAdmin && dlg.mode === "create" ? [{ key: "customer_id", label: "Müşteri (şubesiz kayıt için gerekli)", type: "select",
      clearValues: { branch_id: null, current_playlist_id: null }, options: customers.map((c) => ({ value: c.id, label: c.name })) }] : []),
    { key: "name", label: "Cihaz Adı", placeholder: "Örn. Mağaza Player" },
    {
      key: "branch_id",
      label: "Şube",
      type: "select",
      nullable: true,
      placeholder: "Şube seçin",
      options: [{ value: null, label: "Atamayı kaldır" }, ...branches.filter((b) => !cid || b.customer_id === cid).map((b) => ({ value: b.id, label: b.name }))],
    },
    ...(dlg.mode === "edit"
      ? [{
          key: "current_playlist_id",
          label: "Atanmış Çalma Listesi",
          type: "select",
          nullable: true,
          placeholder: "Çalma listesi seçin",
          options: [{ value: null, label: "Atamayı kaldır" }, ...playlists.filter((p) => p.customer_id === cid).map((p) => ({ value: p.id, label: p.name }))],
        }]
      : []),
    { key: "volume", label: "Varsayılan Ses (0-100)", type: "number" },
    { key: "activated", label: "Aktif (Windows Player erişimi)", type: "switch" },
  ];
  };

  return (
    <div className="space-y-6">
      {live.error && <p role="alert" className="text-sm text-rose-700">{live.error}</p>}
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-tight text-slate-900">Windows Oyuncuları</h1>
          <p className="text-sm text-slate-500 mt-1">Şubelere atanmış Windows Player cihazlarının canlı durumu</p>
        </div>
        <div className="flex gap-2">
          <Button
            className="bg-[#0F172A] hover:bg-[#1E293B] text-white"
            data-testid="add-device-button"
            onClick={() => setDlg({ open: true, mode: "create", data: { volume: 50, activated: false } })}
          >
            <Plus className="w-4 h-4 mr-1.5" /> Yeni Cihaz
          </Button>
          <Button
            className="bg-[#C5A059] hover:bg-[#B38F46] text-white"
            data-testid="sync-devices-button"
            onClick={() => { load(); toast.success("Cihaz listesi yenilendi"); }}
          >
            <RefreshCw className="w-4 h-4 mr-1.5" /> Yenile
          </Button>
        </div>
      </div>

      <Card className="bg-white border-slate-200/80 shadow-sm overflow-hidden">
        <div className="p-4 border-b border-slate-100 flex flex-col md:flex-row gap-3 items-center justify-between">
          <div className="relative w-full md:w-96">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <Input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Cihaz adı, IP veya şube ara..."
              className="pl-9 bg-white"
              data-testid="devices-search-input"
            />
          </div>
          <div className="flex items-center gap-3 w-full md:w-auto">
            <Select value={statusFilter} onValueChange={setStatusFilter}>
              <SelectTrigger className="w-44 bg-white" data-testid="devices-status-filter">
                <SelectValue placeholder="Durum" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">Tüm Durumlar</SelectItem>
                <SelectItem value="online">Çevrimiçi</SelectItem>
                <SelectItem value="offline">Çevrimdışı</SelectItem>
              </SelectContent>
            </Select>
            <div className="text-xs text-slate-500 font-mono uppercase tracking-widest whitespace-nowrap">{filtered.length} cihaz</div>
          </div>
        </div>

        <div className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow className="bg-slate-50/60">
                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500">Cihaz</TableHead>
                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500">Şube</TableHead>
                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500">Durum</TableHead>
                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500">Aktivasyon</TableHead>
                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500">Şu An Çalıyor</TableHead>
                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500">Ses</TableHead>
                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500">IP</TableHead>
                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500">Sürüm</TableHead>
                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500">Son Görülme</TableHead>
                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500 text-right">İşlemler</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {filtered.map((d) => (
                <TableRow key={d.id} className="hover:bg-[#FAF9F6]" data-testid={`device-row-${d.id}`}>
                  <TableCell>
                    <div className="flex items-center gap-3">
                      <div className={`w-9 h-9 rounded-lg flex items-center justify-center ${d.status === "online" ? "bg-emerald-50" : "bg-rose-50"}`}>
                        {d.status === "online" ? <Wifi className="w-4 h-4 text-emerald-600" /> : <WifiOff className="w-4 h-4 text-rose-600" />}
                      </div>
                      <div>
                        <div className="font-mono text-sm font-semibold text-slate-900">{d.device_uid}</div>
                        <div className="text-[11px] text-slate-400">{d.name}</div>
                      </div>
                    </div>
                  </TableCell>
                  <TableCell className="text-slate-700 font-medium">{d.branch_name}</TableCell>
                  <TableCell>
                    <Badge
                      data-testid={`device-status-${d.id}`}
                      className={`${
                        d.status === "online"
                          ? "bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-50"
                          : "bg-rose-50 text-rose-700 border-rose-200 hover:bg-rose-50"
                      } border font-semibold`}
                    >
                      <span className={`w-1.5 h-1.5 rounded-full mr-1.5 ${d.status === "online" ? "bg-emerald-500" : "bg-rose-500"}`} />
                      {d.status === "online" ? "Çevrimiçi" : "Çevrimdışı"}
                    </Badge>
                  </TableCell>
                  <TableCell>
                    <Badge
                      variant="outline"
                      className={`text-[10px] font-semibold ${
                        d.activated ? "border-[#C5A059]/50 text-[#8b6f2f] bg-[#C5A059]/5" : "border-slate-300 text-slate-500"
                      }`}
                    >
                      {d.activated ? "Aktif" : "Pasif"}
                    </Badge>
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center gap-2 text-sm text-slate-700">
                      {d.status === "online" && d.playback_state === "playing" && (
                        <div className="flex items-end gap-0.5 h-4">
                          <span className="eq-bar" style={{ height: 12 }} />
                          <span className="eq-bar" style={{ height: 12 }} />
                          <span className="eq-bar" style={{ height: 12 }} />
                        </div>
                      )}
                      <span className="truncate max-w-[180px]" data-testid={`device-track-${d.id}`}>
                        {d.status === "online" && d.playback_state === "playing"
                          ? (d.audio_source === "emergency" ? "Acil Anons" : d.audio_source === "announcement" ? "Normal Anons" : textValue(d.current_track_title) || textValue(d.current_track_id) || "Parça bilgisi yok")
                          : "—"}
                      </span>
                    </div>
                    <div className="text-[11px] text-slate-500" data-testid={`device-playback-${d.id}`}>
                      {d.status === "online" ? ({ playing: "Çalıyor", retrying: "Tekrar deneniyor", stopped: "Durduruldu", idle: "Bekliyor", error: "Oynatma hatası" }[d.playback_state] || "Oynatma bilgisi yok") : "Çevrimdışı"}
                      {d.status === "online" && typeof d.last_playback_error === "string" && d.last_playback_error ? ` · Hata: ${d.last_playback_error}` : ""}
                    </div>
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center gap-2 text-sm text-slate-700">
                      <Volume2 className="w-3.5 h-3.5 text-slate-400" />
                      {d.status === "online" && Number.isInteger(d.reported_volume) ? `${d.reported_volume}%` : "—"}
                    </div>
                    <div className="text-[11px] text-slate-500">Hedef: {d.volume}%
                      {d.status === "online" && Number.isInteger(d.volume_revision) && d.applied_volume_revision !== d.volume_revision ? " · Onay bekleniyor" : ""}
                    </div>
                  </TableCell>
                  <TableCell className="font-mono text-xs text-slate-600">{textValue(d.ip) || "—"}</TableCell>
                  <TableCell className="font-mono text-xs text-slate-600">{textValue(d.version) ? `v${d.version}` : "—"}</TableCell>
                  <TableCell className="text-xs text-slate-500">{fmtSeen(d.last_seen)}</TableCell>
                  <TableCell className="text-right">
                    <MusicControl device={d} refresh={load} />
                    <div className="inline-flex items-center gap-0.5">
                      <Button variant="ghost" size="sm" data-testid={`device-emergency-${d.id}`} onClick={() => openEmergency(d)}>Acil haklar</Button>
                      <Button variant="ghost" size="icon" title="Anahtar Yenile" data-testid={`device-rotate-key-${d.id}`} onClick={() => rotateKey(d)}>
                        <KeyRound className="w-4 h-4 text-slate-500" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        data-testid={`device-edit-${d.id}`}
                        onClick={() => setDlg({ open: true, mode: "edit", data: d })}
                      >
                        <Pencil className="w-4 h-4 text-slate-500" />
                      </Button>
                      <ConfirmDelete
                        testid={`device-delete-${d.id}`}
                        title="Cihazı sil?"
                        desc={`${d.device_uid} kalıcı olarak silinecek.`}
                        onConfirm={() => remove(d)}
                        trigger={
                          <Button variant="ghost" size="icon" data-testid={`device-delete-btn-${d.id}`}>
                            <Trash2 className="w-4 h-4 text-rose-500" />
                          </Button>
                        }
                      />
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </Card>

      <FormDialog
        open={dlg.open}
        onOpenChange={(v) => setDlg((d) => ({ ...d, open: v }))}
        title={dlg.mode === "create" ? "Yeni Cihaz" : "Cihazı Düzenle"}
        fields={fields}
        initial={dlg.data}
        onSubmit={submit}
        testid="device-form-dialog"
      />

      <Dialog open={!!newKey} onOpenChange={() => setNewKey(null)}>
        <DialogContent data-testid="device-key-dialog">
          <DialogHeader>
            <DialogTitle className="font-display">Cihaz Anahtarı</DialogTitle>
          </DialogHeader>
          <p className="text-sm text-slate-600">
            <span className="font-semibold">{newKey?.name}</span> için üretilen anahtar. Bu anahtar yalnızca bir kez gösterilir — Windows Player kurulumunda kullanın.
          </p>
          <div className="flex items-center gap-2 bg-slate-50 border border-slate-200 rounded-lg p-3">
            <code className="text-xs font-mono text-slate-800 break-all flex-1" data-testid="device-api-key-value">{newKey?.api_key}</code>
            <Button
              variant="ghost"
              size="icon"
              data-testid="device-api-key-copy"
              onClick={() => {
                navigator.clipboard.writeText(newKey?.api_key || "");
                toast.success("Kopyalandı");
              }}
            >
              <Copy className="w-4 h-4" />
            </Button>
          </div>
        </DialogContent>
      </Dialog>
      {isAdmin ? <FormDialog open={emergencyDlg.open}
        onOpenChange={(open) => setEmergencyDlg((value) => ({ ...value, open }))}
        title="Cihaz Acil Anons Hakları"
        description={`Ay: ${emergencyDlg.data.month || "—"} · Kullanılan: ${emergencyDlg.data.used ?? 0} · Bekleyen: ${emergencyDlg.data.reserved ?? 0} · Kalan: ${emergencyDlg.data.remaining ?? 0}. Takvim ayı seçilen saat dilimine göre hesaplanır; timezone/limit değişikliği geçmiş kullanımı silmez.`}
        fields={[{ key: "limit", label: "Aylık limit", type: "number" }, { key: "timezone", label: "Saat dilimi (IANA)" },
          { key: "locale", label: "Cihazda kurulu ses dili", type: "select", options: [{ value: "tr-TR", label: "Türkçe" }, { value: "en-US", label: "English" }] },
          { key: "enabled", label: "Acil anons açık", type: "switch" }]}
        initial={emergencyDlg.data} testid="emergency-policy-dialog"
        onSubmit={async (form) => {
          await api.patch(`/devices/${emergencyDlg.data.id}/emergency`, { limit: form.limit, timezone: form.timezone, locale: form.locale, enabled: !!form.enabled });
          toast.success("Acil anons politikası güncellendi");
        }} /> : <Dialog open={emergencyDlg.open} onOpenChange={(open) => setEmergencyDlg((value) => ({ ...value, open }))}>
        <DialogContent data-testid="emergency-readonly-dialog"><DialogHeader><DialogTitle>Acil Anons Hakları</DialogTitle></DialogHeader>
          <p>Ay: {emergencyDlg.data.month} · Kalan: {emergencyDlg.data.remaining} / {emergencyDlg.data.limit} · Kullanılan: {emergencyDlg.data.used} · Bekleyen: {emergencyDlg.data.reserved}</p>
          <p>Limit ve saat dilimini yalnız XRAS değiştirebilir.</p>
        </DialogContent>
      </Dialog>}
    </div>
  );
}
