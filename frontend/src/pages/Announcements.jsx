import AutomationPanel from "../components/AutomationPanel";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, getList } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Card } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Badge } from "../components/ui/badge";
import { Input } from "../components/ui/input";
import { Plus, Play, Search, Megaphone, Clock, MapPin, Pencil, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { FormDialog, ConfirmDelete, errMsg } from "../components/FormDialog";
import { AudioPreviewButton } from "../components/AudioPreview";
import { DeliveryHistory } from "../components/OperationsPanel";
import { broadcastScope, pendingBroadcast, confirmBroadcast } from "../lib/broadcastRequests";

const priorityLabel = (p) => (p >= 8 ? "Yüksek" : p >= 5 ? "Orta" : "Düşük");
const priorityClass = (p) =>
  p >= 8
    ? "bg-rose-50 text-rose-700 border-rose-200"
    : p >= 5
    ? "bg-amber-50 text-amber-700 border-amber-200"
    : "bg-slate-100 text-slate-600 border-slate-200";

export default function Announcements() {
  const { isAdmin, customerId, user } = useAuth();
  const [customers, setCustomers] = useState([]);
  const [items, setItems] = useState([]);
  const [branches, setBranches] = useState([]);
  const [devices, setDevices] = useState([]);
  const [broadcasting, setBroadcasting] = useState({});
  const [tracking, setTracking] = useState(null);
  const broadcastRef = useRef({});
  const [q, setQ] = useState("");
  const [dlg, setDlg] = useState({ open: false, mode: "create", data: {} });
  const pendingRef = useRef(null);
  const [pending, setPending] = useState(null);

  const load = () => getList("/announcements").then((r) => setItems(r.data)).catch((e) => toast.error(errMsg(e)));
  useEffect(() => {
    load();
    getList("/branches").then((r) => setBranches(r.data)).catch((e) => toast.error(errMsg(e)));
    getList("/devices").then((r) => setDevices(r.data)).catch((e) => toast.error(errMsg(e)));
    if (isAdmin) getList("/customers").then((r) => setCustomers(r.data)).catch((e) => toast.error(errMsg(e)));
  }, [isAdmin]);

  const branchName = useMemo(() => Object.fromEntries(branches.map((b) => [b.id, b.name])), [branches]);
  const filtered = items.filter((i) => !q || i.name.toLowerCase().includes(q.toLowerCase()));

  const submit = async (form) => {
    const cid = isAdmin ? (dlg.mode === "create" ? form.customer_id : dlg.data.customer_id) : customerId;
    if (!cid || (isAdmin && dlg.mode === "create" && !customers.some((c) => c.id === cid))) {
      throw new Error("Lütfen müşteri seçin.");
    }
    if ((form.target_branch_ids || []).some((id) => !branches.some((b) => b.id === id && b.customer_id === cid))) {
      throw new Error("Seçilen şubeler aynı müşteriye ait olmalı.");
    }
    if ((form.target_device_ids || []).some((id) => !devices.some((d) => d.id === id && d.customer_id === cid))) {
      throw new Error("Seçilen cihazlar aynı müşteriye ait olmalı.");
    }
    const body = {
      ...(isAdmin && dlg.mode === "create" ? { customer_id: cid } : {}),
      name: form.name,
      message_text: form.message_text || "",
      duration: form.duration || "00:30",
      language: form.language || "TR",
      priority: form.priority ?? 5,
      target_branch_ids: form.target_branch_ids || [],
      target_device_ids: form.target_device_ids || [],
      active: !!form.active,
    };
    try {
      let annId;
      if (dlg.mode === "create") {
        if (pendingRef.current) {
          if (pendingRef.current.customerId !== cid) throw new Error("Ses retry için kayıtlı müşteriyi koruyun; müşteri değişikliği yeni işlem gerektirir.");
          annId = pendingRef.current.id;
          await api.patch(`/announcements/${annId}`, { ...body, customer_id: undefined, active: form.audio_file ? false : body.active });
        } else {
          const r = await api.post("/announcements", { ...body, active: form.audio_file ? false : body.active });
          annId = r.data.id;
          pendingRef.current = { id: annId, customerId: cid, uploadedFile: null };
          setPending(pendingRef.current);
        }
      } else {
        await api.patch(`/announcements/${dlg.data.id}`, body);
        annId = dlg.data.id;
      }
      if (form.audio_file && pendingRef.current?.uploadedFile !== form.audio_file) {
        const fd = new FormData();
        fd.append("file", form.audio_file);
        await api.post(`/announcements/${annId}/audio`, fd);
        if (pendingRef.current) pendingRef.current.uploadedFile = form.audio_file;
      }
      if (dlg.mode === "create" && form.audio_file) await api.patch(`/announcements/${annId}`, { active: body.active });
      toast.success(dlg.mode === "create" ? "Anons oluşturuldu" : "Anons güncellendi");
      pendingRef.current = null;
      setPending(null);
      load();
    } catch (e) {
      throw e;
    }
  };

  const remove = async (a) => {
    try {
      await api.delete(`/announcements/${a.id}`);
      toast.success(`${a.name} silindi`);
      load();
    } catch (e) {
      toast.error(errMsg(e));
    }
  };

  const broadcast = async (a) => {
    const request = broadcastRef.current[a.id] || { busy: false };
    if (request.busy) return;
    request.busy = true;
    broadcastRef.current[a.id] = request;
    setBroadcasting((value) => ({ ...value, [a.id]: true }));
    try {
      const scope = broadcastScope(api.defaults.baseURL, user, a);
      request.id = pendingBroadcast(scope); // Persist before sending; timeout/reload preserves identity.
      await api.post(`/announcements/${a.id}/broadcast`, { request_id: request.id });
      confirmBroadcast(scope, request.id);
      setTracking(a.id);
      delete broadcastRef.current[a.id];
      toast.success("Anons hedef cihazlar için sıraya alındı. Çevrimdışı cihazlar 5 dakika içinde bağlanmalı.");
    } catch (error) {
      toast.error(errMsg(error));
    } finally {
      request.busy = false;
      setBroadcasting((value) => ({ ...value, [a.id]: false }));
    }
  };

  return (
    <div className="space-y-6">
      <AutomationPanel />
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-tight text-slate-900">Anonslar & Sesli Mesajlar</h1>
          <p className="text-sm text-slate-500 mt-1">Ses dosyasını yükleyin; Yayınla ile hedef cihazlarda bir kez oynatın. Zamanlanmış anonslar otomatik çalışır.</p>
        </div>
        <Button
          className="bg-[#0F172A] hover:bg-[#1E293B] text-white"
          data-testid="upload-announcement-button"
          onClick={() => setDlg({ open: true, mode: "create", data: { active: true, priority: 5, language: "TR", target_branch_ids: [] } })}
        >
          <Plus className="w-4 h-4 mr-1.5" /> Yeni Anons
        </Button>
      </div>

      <div className="relative w-full sm:max-w-md">
        <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
        <Input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Anons ara..."
          className="pl-9 bg-white"
          data-testid="announcements-search-input"
        />
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        {filtered.map((a) => (
          <Card
            key={a.id}
            data-testid={`announcement-card-${a.id}`}
            className="p-5 bg-white border border-slate-200/80 shadow-sm hover:shadow-md transition-all duration-300"
          >
            <div className="flex items-start gap-4">
              <div className="w-12 h-12 rounded-xl bg-[#0F172A] text-[#C5A059] flex items-center justify-center shrink-0">
                <Megaphone className="w-5 h-5" />
              </div>
              <div className="flex-1 min-w-0">
                <Button size="sm" variant="outline" data-testid={`track-announcement-${a.id}`} onClick={() => setTracking(tracking === a.id ? null : a.id)}>Yayın sonuçları</Button>
                {tracking === a.id && <DeliveryHistory announcementId={a.id} devices={devices} />}
                <div className="flex items-start justify-between gap-3">
                  <h3 className="font-display text-base font-semibold text-slate-900 truncate">{a.name}</h3>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <Badge className={`text-[10px] border font-semibold ${priorityClass(a.priority)} hover:${priorityClass(a.priority)}`}>
                      {priorityLabel(a.priority)}
                    </Badge>
                    <Badge
                      className={`text-[10px] border font-semibold ${
                        a.active
                          ? "bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-50"
                          : "bg-slate-100 text-slate-600 border-slate-200 hover:bg-slate-100"
                      }`}
                    >
                      {a.active ? "Aktif" : "Pasif"}
                    </Badge>
                  </div>
                </div>
                {a.message_text && <p className="text-xs text-slate-500 mt-1 truncate">{a.message_text}</p>}
                <div className="flex items-center gap-4 mt-2 text-xs text-slate-500">
                  <span className="flex items-center gap-1"><Clock className="w-3 h-3" /> {a.duration}</span>
                  <span className="font-mono uppercase">{a.language}</span>
                </div>
                <div className="mt-3 flex items-center gap-1.5 text-xs text-slate-600">
                  <MapPin className="w-3 h-3 text-slate-400" />
                  <span className="truncate">
                    {(a.target_branch_ids || []).length === 0
                      ? ((a.target_device_ids || []).length ? `${a.target_device_ids.length} cihaz` : "Tüm şubeler ve cihazlar")
                      : (a.target_branch_ids || []).map((id) => branchName[id]).filter(Boolean).slice(0, 3).join(", ") +
                        ((a.target_branch_ids || []).length > 3 ? ` +${a.target_branch_ids.length - 3}` : "")}
                  </span>
                </div>
                <div className="mt-4 pt-4 border-t border-slate-100 flex items-center justify-between">
                  {a.has_file ? (
                    <AudioPreviewButton url={`/audio/announcement/${a.id}`} testid={`preview-announcement-${a.id}`} />
                  ) : (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="text-slate-400"
                      data-testid={`preview-announcement-${a.id}`}
                      onClick={() => toast.info("Bu anons için ses dosyası yüklenmemiş")}
                    >
                      <Play className="w-3.5 h-3.5 mr-1" /> Önizle
                    </Button>
                  )}
                  <div className="flex items-center gap-0.5">
                    <Button size="sm" variant="outline" disabled={!a.active || !a.has_file || !!broadcasting[a.id]}
                      data-testid={`broadcast-announcement-${a.id}`} onClick={() => broadcast(a)}>
                      <Megaphone className="w-3.5 h-3.5 mr-1" /> Yayınla
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="h-8 w-8"
                      data-testid={`announcement-edit-${a.id}`}
                      onClick={() => setDlg({ open: true, mode: "edit", data: a })}
                    >
                      <Pencil className="w-3.5 h-3.5 text-slate-500" />
                    </Button>
                    <ConfirmDelete
                      testid={`announcement-delete-${a.id}`}
                      title="Anonsu sil?"
                      desc={`${a.name} kalıcı olarak silinecek.`}
                      onConfirm={() => remove(a)}
                      trigger={
                        <Button variant="ghost" size="icon" className="h-8 w-8" data-testid={`announcement-delete-btn-${a.id}`}>
                          <Trash2 className="w-3.5 h-3.5 text-rose-500" />
                        </Button>
                      }
                    />
                  </div>
                </div>
              </div>
            </div>
          </Card>
        ))}
      </div>

      <FormDialog
        open={dlg.open}
        onOpenChange={(v) => { if (!v) { if (pendingRef.current) load(); pendingRef.current = null; setPending(null); } setDlg((d) => ({ ...d, open: v })); }}
        description={pending ? "Kayıt pasif taslak olarak oluşturuldu. Yeniden deneme aynı kaydı kullanır. İptal ederseniz taslak listede kalır." : undefined}
        title={dlg.mode === "create" ? "Yeni Anons" : "Anonsu Düzenle"}
        fields={(form) => [
          ...(isAdmin && dlg.mode === "create" ? [{
            key: "customer_id", label: "Müşteri", type: "select", disabled: !!pending,
            clearFields: ["target_branch_ids", "target_device_ids"],
            options: customers.map((c) => ({ value: c.id, label: c.name })),
          }] : []),
          { key: "name", label: "Anons Adı" },
          { key: "message_text", label: "Anons Metni", type: "textarea" },
          { key: "duration", label: "Süre", placeholder: "00:30" },
          {
            key: "language",
            label: "Dil",
            type: "select",
            options: [
              { value: "TR", label: "Türkçe" },
              { value: "EN", label: "İngilizce" },
            ],
          },
          { key: "priority", label: "Öncelik (1-10)", type: "number" },
          {
            key: "target_branch_ids",
            label: "Hedef Şubeler (şube ve cihaz boşsa tümü)",
            type: "multiselect",
            options: branches.filter((b) => b.customer_id === (isAdmin
              ? (dlg.mode === "create" ? form.customer_id : dlg.data.customer_id)
              : customerId)).map((b) => ({ value: b.id, label: b.name })),
          },
          { key: "target_device_ids", label: "Hedef Cihazlar", type: "multiselect",
            options: devices.filter((d) => d.customer_id === (isAdmin
              ? (dlg.mode === "create" ? form.customer_id : dlg.data.customer_id)
              : customerId)).map((d) => ({ value: d.id, label: d.name })) },
          { key: "audio_file", label: "Ses Dosyası (MP3, WAV, M4A — maks 25MB)", type: "file" },
          { key: "active", label: "Aktif", type: "switch" },
        ]}
        initial={dlg.data}
        onSubmit={submit}
        testid="announcement-form-dialog"
      />
    </div>
  );
}
