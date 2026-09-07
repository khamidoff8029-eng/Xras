import { useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import { Card } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Badge } from "../components/ui/badge";
import { Calendar } from "../components/ui/calendar";
import { Plus, ListMusic, Megaphone, Pencil, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { FormDialog, ConfirmDelete, errMsg } from "../components/FormDialog";

const DAYS = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"];

export default function Scheduling() {
  const [schedules, setSchedules] = useState([]);
  const [branches, setBranches] = useState([]);
  const [playlists, setPlaylists] = useState([]);
  const [announcements, setAnnouncements] = useState([]);
  const [date, setDate] = useState(new Date());
  const [dlg, setDlg] = useState({ open: false, mode: "create", data: {} });

  const load = () => api.get("/schedules").then((r) => setSchedules(r.data));
  useEffect(() => {
    load();
    api.get("/branches").then((r) => setBranches(r.data));
    api.get("/playlists").then((r) => setPlaylists(r.data));
    api.get("/announcements").then((r) => setAnnouncements(r.data));
  }, []);

  const branchName = useMemo(() => Object.fromEntries(branches.map((b) => [b.id, b.name])), [branches]);

  const hours = Array.from({ length: 18 }, (_, i) => 6 + i);
  const parseHour = (t) => parseInt((t || "00:00").split(":")[0], 10);
  const parseStart = (s) => parseHour(s.start_time);
  const parseEnd = (s) => (s.end_time ? parseHour(s.end_time) : parseHour(s.start_time) + 1);

  const refType = dlg.data.type || "playlist";
  const refOptions = (refType === "playlist" ? playlists : announcements).map((r) => ({ value: r.id, label: r.name }));

  const submit = async (form) => {
    const body = {
      title: form.title,
      type: form.type || "playlist",
      ref_id: form.ref_id,
      date: form.date || null,
      start_time: form.start_time,
      end_time: form.end_time || null,
      days: form.days || [],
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
      toast.error(errMsg(e));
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

  const fields = [
    { key: "title", label: "Zamanlama Adı" },
    {
      key: "type",
      label: "Tür",
      type: "select",
      options: [
        { value: "playlist", label: "Çalma Listesi" },
        { value: "announcement", label: "Anons" },
      ],
    },
    { key: "ref_id", label: refType === "playlist" ? "Çalma Listesi" : "Anons", type: "select", options: refOptions },
    { key: "start_time", label: "Başlangıç Saati", type: "time" },
    { key: "end_time", label: "Bitiş Saati (opsiyonel)", type: "time" },
    { key: "days", label: "Günler", type: "multiselect", options: DAYS.map((d) => ({ value: d, label: d })) },
    {
      key: "target_branch_ids",
      label: "Hedef Şubeler",
      type: "multiselect",
      options: branches.map((b) => ({ value: b.id, label: b.name })),
    },
    { key: "active", label: "Aktif", type: "switch" },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-tight text-slate-900">Zamanlama & Takvim</h1>
          <p className="text-sm text-slate-500 mt-1">Günlük çalma listesi ve anons zamanlamanız</p>
        </div>
        <Button
          className="bg-[#C5A059] hover:bg-[#B38F46] text-white"
          data-testid="schedule-announcement-button"
          onClick={() => setDlg({ open: true, mode: "create", data: { active: true, type: "playlist", days: [], target_branch_ids: [] } })}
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
              {schedules.filter((s) => s.active).map((s) => {
                const start = parseStart(s);
                const end = parseEnd(s);
                const startPct = ((start - 6) / 18) * 100;
                const widthPct = Math.max(((end - start) / 18) * 100, 3);
                return (
                  <div key={s.id} data-testid={`schedule-row-${s.id}`} className="relative h-12 rounded-lg bg-slate-50 border border-slate-100">
                    <div
                      className={`absolute top-0 bottom-0 rounded-lg flex items-center gap-2 px-3 text-white text-xs font-semibold overflow-hidden ${
                        s.type === "playlist" ? "bg-[#C5A059]" : "bg-[#0F172A]"
                      }`}
                      style={{ left: `${Math.max(startPct, 0)}%`, width: `${Math.min(widthPct, 100)}%` }}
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
                      {(s.days || []).length ? s.days.join(", ") : "Her gün"} · {s.start_time}{s.end_time ? ` - ${s.end_time}` : ""}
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
