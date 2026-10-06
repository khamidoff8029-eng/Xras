import { useEffect, useState } from "react";
import { api } from "../lib/api";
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

const fmtSeen = (iso) => (iso ? new Date(iso).toLocaleString("tr-TR", { dateStyle: "short", timeStyle: "short" }) : "—");

export default function Devices() {
  const { isAdmin } = useAuth();
  const [devices, setDevices] = useState([]);
  const [branches, setBranches] = useState([]);
  const [playlists, setPlaylists] = useState([]);
  const [q, setQ] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [dlg, setDlg] = useState({ open: false, mode: "create", data: {} });
  const [newKey, setNewKey] = useState(null);

  const load = () => api.get("/devices").then((r) => setDevices(r.data));
  useEffect(() => {
    load();
    api.get("/branches").then((r) => setBranches(r.data));
    api.get("/playlists").then((r) => setPlaylists(r.data));
  }, []);

  const filtered = devices.filter((d) => {
    if (statusFilter !== "all" && d.status !== statusFilter) return false;
    if (!q) return true;
    const t = q.toLowerCase();
    return (
      d.name.toLowerCase().includes(t) ||
      (d.device_uid || "").toLowerCase().includes(t) ||
      (d.ip || "").toLowerCase().includes(t) ||
      (d.branch_name || "").toLowerCase().includes(t)
    );
  });

  const submit = async (form) => {
    try {
      if (dlg.mode === "create") {
        const branch = branches.find((b) => b.id === form.branch_id);
        if (isAdmin && !branch?.customer_id) {
          toast.error("Lütfen müşterisi belirli bir şube seçin.");
          return;
        }
        const res = await api.post("/devices", {
          ...(isAdmin ? { customer_id: branch.customer_id } : {}),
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
    } catch (e) {
      toast.error(errMsg(e));
    }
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

  const fields = [
    { key: "name", label: "Cihaz Adı", placeholder: "Örn. Mağaza Player" },
    {
      key: "branch_id",
      label: "Şube",
      type: "select",
      placeholder: "Şube seçin",
      options: branches.map((b) => ({ value: b.id, label: b.name })),
    },
    ...(dlg.mode === "edit"
      ? [{
          key: "current_playlist_id",
          label: "Atanmış Çalma Listesi",
          type: "select",
          placeholder: "Çalma listesi seçin",
          options: playlists.map((p) => ({ value: p.id, label: p.name })),
        }]
      : []),
    { key: "volume", label: "Varsayılan Ses (0-100)", type: "number" },
    { key: "activated", label: "Aktif (Windows Player erişimi)", type: "switch" },
  ];

  return (
    <div className="space-y-6">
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
                      {d.status === "online" && d.current_playlist !== "—" && (
                        <div className="flex items-end gap-0.5 h-4">
                          <span className="eq-bar" style={{ height: 12 }} />
                          <span className="eq-bar" style={{ height: 12 }} />
                          <span className="eq-bar" style={{ height: 12 }} />
                        </div>
                      )}
                      <span className="truncate max-w-[160px]">{d.current_playlist}</span>
                    </div>
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center gap-2 text-sm text-slate-700">
                      <Volume2 className="w-3.5 h-3.5 text-slate-400" />
                      {d.volume}%
                    </div>
                  </TableCell>
                  <TableCell className="font-mono text-xs text-slate-600">{d.ip || "—"}</TableCell>
                  <TableCell className="font-mono text-xs text-slate-600">{d.version ? `v${d.version}` : "—"}</TableCell>
                  <TableCell className="text-xs text-slate-500">{fmtSeen(d.last_seen)}</TableCell>
                  <TableCell className="text-right">
                    <div className="inline-flex items-center gap-0.5">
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
    </div>
  );
}
