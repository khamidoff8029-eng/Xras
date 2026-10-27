import AutomationPanel from "../components/AutomationPanel";
import { useEffect, useMemo, useState } from "react";
import { api, getList } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { DAYS, dateKey, occursOn, minutes, validTiming } from "../lib/scheduling";
import { Card } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Badge } from "../components/ui/badge";
import { Calendar } from "../components/ui/calendar";
import { Plus, ListMusic, Megaphone, Pencil, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { FormDialog, ConfirmDelete, errMsg } from "../components/FormDialog";

export default function Scheduling() {
  const { isAdmin, customerId } = useAuth();
  const [customers, setCustomers] = useState([]);
  const [schedules, setSchedules] = useState([]);
  const [branches, setBranches] = useState([]);
  const [devices, setDevices] = useState([]);
  const [playlists, setPlaylists] = useState([]);
  const [announcements, setAnnouncements] = useState([]);
  const [date, setDate] = useState(new Date());
  const [dlg, setDlg] = useState({ open: false, mode: "create", data: {} });

  const load = () => getList("/schedules").then((r) => setSchedules(r.data)).catch((e) => toast.error(errMsg(e)));
  useEffect(() => {
    load();
    getList("/branches").then((r) => setBranches(r.data)).catch((e) => toast.error(errMsg(e)));
    getList("/devices").then((r) => setDevices(r.data)).catch((e) => toast.error(errMsg(e)));
    getList("/playlists").then((r) => setPlaylists(r.data)).catch((e) => toast.error(errMsg(e)));
    getList("/announcements").then((r) => setAnnouncements(r.data)).catch((e) => toast.error(errMsg(e)));
    if (isAdmin) getList("/customers").then((r) => setCustomers(r.data)).catch((e) => toast.error(errMsg(e)));
  }, [isAdmin]);

  const branchName = useMemo(() => Object.fromEntries(branches.map((b) => [b.id, b.name])), [branches]);

  const hours = Array.from({ length: 24 }, (_, i) => i);
  const formCustomer = (form) => isAdmin
    ? (dlg.mode === "create" ? form.customer_id : dlg.data.customer_id) : customerId;
  const contentOptions = (form) => (form.type === "announcement" ? announcements : playlists)
    .filter((r) => r.customer_id === formCustomer(form));

  const submit = async (form) => {
    const cid = formCustomer(form);
    if (!cid || (isAdmin && dlg.mode === "create" && !customers.some((c) => c.id === cid))) {
      throw new Error("Lütfen müşteri seçin.");
    }
    if (!["playlist", "announcement"].includes(form.type) || !contentOptions(form).some((r) => r.id === form.ref_id)) {
      throw new Error("Seçilen müşteri ve türe ait içerik seçin.");
    }
    if ((form.target_branch_ids || []).some((id) => !branches.some((b) => b.id === id && b.customer_id === cid))) {
      throw new Error("Seçilen şubeler aynı müşteriye ait olmalı.");
    }
    if ((form.target_device_ids || []).some((id) => !devices.some((d) => d.id === id && d.customer_id === cid))) {
      throw new Error("Seçilen cihazlar aynı müşteriye ait olmalı.");
    }
    if (!validTiming(form)) throw new Error("Geçerli başlangıç ve aynı gün içinde daha geç bir bitiş saati seçin.");
    const body = {
      ...(isAdmin && dlg.mode === "create" ? { customer_id: cid } : {}),
      title: form.title,
      type: form.type || "playlist",
      ref_id: form.ref_id,
      date: form.date || null,
      start_time: form.start_time,
      end_time: form.end_time || null,
      days: form.days || [],
      timezone: form.timezone || "Europe/Istanbul",
      priority: form.priority ?? 5,
      target_branch_ids: form.target_branch_ids || [],
      target_device_ids: form.target_device_ids || [],
      active: !!form.active,
    };
    try {
      if (dlg.mode === "create") {
        await api.post("/schedules", body);
        toast.success("Zamanlama oluşturuldu");
      } else {
        await api.patch(`/schedules/${dlg.data.id}`, body);
        toast.success("Zamanlama güncellendi");
      }
      load();
    } catch (e) {
      throw e;
    }
  };

  const remove = async (s) => {
    try {
      await api.delete(`/schedules/${s.id}`);
      toast.success(`${s.title} silindi`);
      load();
    } catch (e) {
      toast.error(errMsg(e));
    }
  };

  const fields = (form) => [
    ...(isAdmin && dlg.mode === "create" ? [{
      key: "customer_id", label: "Müşteri", type: "select",
      clearFields: ["target_branch_ids", "target_device_ids"], clearValues: { ref_id: "" },
      options: customers.map((c) => ({ value: c.id, label: c.name })),
    }] : []),
    { key: "title", label: "Zamanlama Adı" },
    {
      key: "type",
      label: "Tür",
      type: "select",
      clearValues: { ref_id: "" },
      options: [
        { value: "playlist", label: "Çalma Listesi" },
        { value: "announcement", label: "Anons" },
      ],
    },
    { key: "ref_id", label: form.type === "announcement" ? "Anons" : "Çalma Listesi", type: "select",
      options: contentOptions(form).map((r) => ({ value: r.id, label: r.name })) },
    { key: "date", label: "Tarih (boş = günlere göre tekrar)", type: "date" },
    { key: "start_time", label: "Başlangıç Saati", type: "time" },
    { key: "end_time", label: "Bitiş Saati (opsiyonel)", type: "time" },
    { key: "timezone", label: "Saat Dilimi (IANA)", placeholder: "Europe/Istanbul" },
    { key: "priority", label: "Öncelik (1-10; yüksek önce)", type: "number" },
    { key: "days", label: "Günler", type: "multiselect", options: DAYS.map((d) => ({ value: d, label: d })) },
    {
      key: "target_branch_ids",
      label: "Hedef Şubeler",
      type: "multiselect",
      options: branches.filter((b) => b.customer_id === formCustomer(form)).map((b) => ({ value: b.id, label: b.name })),
    },
    { key: "target_device_ids", label: "Hedef Cihazlar (şube ve cihaz boşsa tümü)", type: "multiselect",
      options: devices.filter((d) => d.customer_id === formCustomer(form)).map((d) => ({ value: d.id, label: d.name })) },
    { key: "active", label: "Aktif", type: "switch" },
  ];

  return (
    <div className="space-y-6">
      <AutomationPanel />
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-tight text-slate-900">Zamanlama & Takvim</h1>
          <p className="text-sm text-slate-500 mt-1">Günlük çalma listesi ve anons zamanlamanız</p>
          <p className="text-xs text-slate-500">Saatler seçilen saat dilimindedir. Tarih ve gün birlikte uygulanır. Playlist bitiş boşsa gün sonuna kadar; anons başlangıçta bir kez çalışır ve en fazla 5 dakika gecikmeyle alınır. Çakışmada yüksek öncelik kazanır; bitişte cihazın listesine dönülür.</p>
        </div>
        <Button
          className="bg-[#C5A059] hover:bg-[#B38F46] text-white"
          data-testid="schedule-announcement-button"
          onClick={() => setDlg({ open: true, mode: "create", data: { active: true, type: "playlist", date: dateKey(date), days: [], target_branch_ids: [], timezone: "Europe/Istanbul", priority: 5 } })}
        >
          <Plus className="w-4 h-4 mr-1.5" /> Yeni Zamanlama
        </Button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <Card className="p-5 bg-white border border-slate-200/80 shadow-sm">
          <h2 className="font-display text-lg font-semibold text-slate-900 mb-4">Takvim</h2>
          <Calendar mode="single" selected={date} onSelect={setDate} className="rounded-md" data-testid="schedule-calendar" />
          <div className="mt-4 pt-4 border-t border-slate-100 space-y-2 text-xs">
            <div className="flex items-center gap-2 text-slate-600">
              <span className="w-2 h-2 rounded-full bg-[#C5A059]" />
              Çalma listesi zamanlaması
            </div>
            <div className="flex items-center gap-2 text-slate-600">
              <span className="w-2 h-2 rounded-full bg-slate-800" />
              Anons zamanlaması
            </div>
          </div>
        </Card>

        <Card className="lg:col-span-2 p-5 bg-white border border-slate-200/80 shadow-sm overflow-hidden">
          <div className="flex items-center justify-between mb-4">
            <h2 className="font-display text-lg font-semibold text-slate-900">Günlük Zaman Çizelgesi</h2>
            <div className="text-xs text-slate-500 font-mono uppercase tracking-widest">
              {date?.toLocaleDateString("tr-TR", { weekday: "long", day: "numeric", month: "long" })}
            </div>
          </div>

          <div className="relative overflow-x-auto">
            <div className="flex text-[10px] text-slate-400 font-mono uppercase min-w-[720px]">
              {hours.map((h) => (
                <div key={h} className="flex-1 border-l border-slate-100 pl-1 py-1">
                  {String(h).padStart(2, "0")}:00
                </div>
              ))}
            </div>

            <div className="space-y-3 mt-3 min-w-[720px]">
              {schedules.filter((s) => occursOn(s, date)).map((s) => {
                const start = minutes(s.start_time);
                const end = s.end_time ? minutes(s.end_time) : (s.type === "playlist" ? 1440 : start);
                if (start === null || end === null || end < start) return null;
                const startPct = (start / 1440) * 100;
                const widthPct = ((end - start) / 1440) * 100;
                return (
                  <div key={s.id} data-testid={`schedule-row-${s.id}`} className="relative h-12 rounded-lg bg-slate-50 border border-slate-100">
                    <div
                      className={`absolute top-0 bottom-0 rounded-lg flex items-center gap-2 px-3 text-white text-xs font-semibold overflow-hidden ${
                        s.type === "playlist" ? "bg-[#C5A059]" : "bg-[#0F172A]"
                      }`}
                      title={`${s.title} · ${s.start_time}${s.end_time ? ` - ${s.end_time}` : (s.type === "playlist" ? " - 24:00" : "")}`}
                      style={{ left: `${startPct}%`, width: s.end_time || s.type === "playlist" ? `${widthPct}%` : "4px" }}
                    >
                      {s.type === "playlist" ? <ListMusic className="w-3.5 h-3.5 shrink-0" /> : <Megaphone className="w-3.5 h-3.5 shrink-0" />}
                      <span className="truncate">{s.title}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="mt-6 pt-4 border-t border-slate-100 space-y-2">
            <h3 className="text-sm font-semibold text-slate-700">Tüm zamanlamalar</h3>
            {schedules.map((s) => (
              <div key={`list-${s.id}`} className="flex items-center justify-between p-3 rounded-lg hover:bg-[#FAF9F6]">
                <div className="flex items-center gap-3 min-w-0">
                  <div className={`w-8 h-8 rounded-lg flex items-center justify-center ${s.type === "playlist" ? "bg-[#C5A059]/10 text-[#8b6f2f]" : "bg-slate-100 text-slate-700"}`}>
                    {s.type === "playlist" ? <ListMusic className="w-4 h-4" /> : <Megaphone className="w-4 h-4" />}
                  </div>
                  <div className="min-w-0">
                    <div className="font-semibold text-slate-900 text-sm truncate">
                      {s.title}
                      {!s.active && <span className="ml-2 text-[10px] text-slate-400 uppercase">(pasif)</span>}
                    </div>
                    <div className="text-xs text-slate-500 font-mono">
                      {s.date ? `${s.date} · ` : ""}{(s.days || []).length ? s.days.join(", ") : "Her gün"} · {s.start_time}{s.end_time ? ` - ${s.end_time}` : ""} · {s.timezone || "Europe/Istanbul"} · Öncelik {s.priority ?? 5}
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-1">
                  <div className="hidden sm:flex items-center gap-1 mr-2">
                    {(s.target_branch_ids || []).slice(0, 3).map((id) => (
                      <Badge key={id} variant="outline" className="text-[10px]">
                        {branchName[id] || id}
                      </Badge>
                    ))}
                    {(s.target_branch_ids || []).length > 3 && (
                      <Badge variant="outline" className="text-[10px]">+{s.target_branch_ids.length - 3}</Badge>
                    )}
                  </div>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-8 w-8"
                    data-testid={`schedule-edit-${s.id}`}
                    onClick={() => setDlg({ open: true, mode: "edit", data: s })}
                  >
                    <Pencil className="w-3.5 h-3.5 text-slate-500" />
                  </Button>
                  <ConfirmDelete
                    testid={`schedule-delete-${s.id}`}
                    title="Zamanlamayı sil?"
                    desc={`${s.title} kalıcı olarak silinecek.`}
                    onConfirm={() => remove(s)}
                    trigger={
                      <Button variant="ghost" size="icon" className="h-8 w-8" data-testid={`schedule-delete-btn-${s.id}`}>
                        <Trash2 className="w-3.5 h-3.5 text-rose-500" />
                      </Button>
                    }
                  />
                </div>
              </div>
            ))}
          </div>
        </Card>
      </div>

      <FormDialog
        open={dlg.open}
        onOpenChange={(v) => setDlg((d) => ({ ...d, open: v }))}
        title={dlg.mode === "create" ? "Yeni Zamanlama" : "Zamanlamayı Düzenle"}
        fields={fields}
        initial={dlg.data}
        onSubmit={submit}
        testid="schedule-form-dialog"
      />
    </div>
  );
}
