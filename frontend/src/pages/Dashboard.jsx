import { useEffect, useState } from "react";
import { api, getList } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Card } from "../components/ui/card";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import {
  Users,
  Building2,
  Wifi,
  WifiOff,
  ListMusic,
  Megaphone,
  ArrowUpRight,
  Activity,
  Volume2,
} from "lucide-react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { errMsg } from "../components/FormDialog";

const METRIC_CONFIG = [
  { key: "total_customers", label: "Toplam Müşteri", icon: Users, tone: "navy", testid: "metric-total-customers", adminOnly: true },
  { key: "total_branches", label: "Toplam Şube", icon: Building2, tone: "navy", testid: "metric-total-branches" },
  { key: "online_devices", label: "Çevrimiçi Cihazlar", icon: Wifi, tone: "green", testid: "metric-online-devices" },
  { key: "offline_devices", label: "Çevrimdışı Cihazlar", icon: WifiOff, tone: "red", testid: "metric-offline-devices" },
  { key: "active_playlists", label: "Aktif Çalma Listeleri", icon: ListMusic, tone: "gold", testid: "metric-active-playlists" },
  { key: "scheduled_announcements", label: "Planlanmış Anonslar", icon: Megaphone, tone: "gold", testid: "metric-scheduled-announcements" },
];

function toneClasses(tone) {
  switch (tone) {
    case "green":
      return { icon: "bg-emerald-50 text-emerald-700", bar: "bg-emerald-500" };
    case "red":
      return { icon: "bg-rose-50 text-rose-700", bar: "bg-rose-500" };
    case "gold":
      return { icon: "bg-[#C5A059]/10 text-[#8b6f2f]", bar: "bg-[#C5A059]" };
    default:
      return { icon: "bg-slate-100 text-slate-700", bar: "bg-slate-900" };
  }
}

export default function Dashboard() {
  const { customerId, isAdmin, user } = useAuth();
  const [summary, setSummary] = useState(null);
  const [devices, setDevices] = useState([]);
  const [schedules, setSchedules] = useState([]);

  useEffect(() => {
    const params = customerId ? { customer_id: customerId } : {};
    Promise.all([
      api.get("/dashboard/summary", { params }),
      getList("/devices", { params }),
      getList("/schedules", { params }),
    ]).then(([s, d, sc]) => {
      setSummary(s.data);
      setDevices(d.data);
      setSchedules(sc.data);
    }).catch((e) => toast.error(errMsg(e)));
  }, [customerId]);

  const metrics = METRIC_CONFIG.filter((m) => !m.adminOnly || isAdmin);

  return (
    <div className="space-y-8">
      {/* Hero header */}
      <div className="relative bg-[#0F172A] rounded-2xl p-6 sm:p-8 overflow-hidden text-white">
        <div className="absolute right-0 top-0 w-72 h-72 rounded-full bg-[#C5A059]/10 blur-3xl" />
        <div className="grain-overlay" />
        <div className="relative flex flex-col lg:flex-row lg:items-end lg:justify-between gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-[0.25em] text-[#C5A059] mb-2">Genel Bakış</div>
            <h1 className="font-display text-3xl sm:text-4xl font-bold tracking-tight">
              Hoş geldin, <span className="text-[#C5A059]">{user?.name?.split(" ")[0]}</span>
            </h1>
            <p className="text-slate-300 mt-2 text-sm sm:text-base max-w-xl">
              {isAdmin
                ? "Tüm müşteriler, şubeler ve cihaz filon canlı görünümde."
                : "İşletmeniz için tüm şubeler ve Windows Player cihazları anlık durum takibinde."}
            </p>
          </div>
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2 px-3 py-2 rounded-lg bg-white/5 border border-white/10">
              <span className="w-2 h-2 rounded-full bg-emerald-400 gold-pulse" />
              <span className="text-xs font-mono uppercase tracking-widest text-slate-200">Sistem Aktif</span>
            </div>
            <Button asChild className="bg-[#C5A059] hover:bg-[#B38F46] text-white" data-testid="hero-manage-devices-btn">
              <Link to="/cihazlar">
                Cihazları Yönet <ArrowUpRight className="w-4 h-4 ml-1" />
              </Link>
            </Button>
          </div>
        </div>
      </div>

      {/* Metrics */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
        {metrics.map(({ key, label, icon: Icon, tone, testid }) => {
          const t = toneClasses(tone);
          return (
            <Card
              key={key}
              data-testid={testid}
              className="relative p-6 bg-white border border-slate-200/80 shadow-sm hover:shadow-md hover:-translate-y-0.5 transition-all duration-300 overflow-hidden group"
            >
              <div className={`absolute top-0 left-0 right-0 h-1 ${t.bar}`} />
              <div className="flex items-start justify-between">
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-500">{label}</div>
                  <div className="mt-3 font-display text-4xl font-extrabold text-slate-900 tracking-tight">
                    {summary?.[key] ?? "—"}
                  </div>
                </div>
                <div className={`w-11 h-11 rounded-xl flex items-center justify-center ${t.icon}`}>
                  <Icon className="w-5 h-5" />
                </div>
              </div>
            </Card>
          );
        })}
      </div>

      {/* Split content */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Live devices */}
        <Card className="lg:col-span-2 p-6 bg-white border border-slate-200/80 shadow-sm">
          <div className="flex items-center justify-between mb-5">
            <div>
              <div className="flex items-center gap-2">
                <Activity className="w-4 h-4 text-[#C5A059]" />
                <h2 className="font-display text-lg font-semibold text-slate-900">Canlı Cihaz Durumu</h2>
              </div>
              <p className="text-xs text-slate-500 mt-1">Windows Player cihazlarınızın anlık görünümü</p>
            </div>
            <Button variant="ghost" size="sm" asChild data-testid="devices-view-all-btn">
              <Link to="/cihazlar" className="text-[#8b6f2f] hover:text-[#C5A059]">
                Tümünü gör <ArrowUpRight className="w-3 h-3 ml-1" />
              </Link>
            </Button>
          </div>
          <div className="space-y-2">
            {devices.slice(0, 6).map((d) => (
              <div
                key={d.id}
                data-testid={`dashboard-device-row-${d.id}`}
                className="flex items-center justify-between p-3 rounded-lg border border-slate-100 hover:border-[#C5A059]/40 hover:bg-[#FAF9F6] transition-colors"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <div
                    className={`w-10 h-10 rounded-lg flex items-center justify-center ${
                      d.status === "online" ? "bg-emerald-50" : "bg-rose-50"
                    }`}
                  >
                    {d.status === "online" ? (
                      <Wifi className="w-4 h-4 text-emerald-600" />
                    ) : (
                      <WifiOff className="w-4 h-4 text-rose-600" />
                    )}
                  </div>
                  <div className="min-w-0">
                    <div className="font-medium text-slate-900 truncate font-mono text-sm">{d.name}</div>
                    <div className="text-xs text-slate-500 truncate">{d.current_playlist}</div>
                  </div>
                </div>
                <div className="flex items-center gap-4">
                  <div className="hidden sm:flex items-center gap-1.5 text-xs text-slate-500">
                    <Volume2 className="w-3 h-3" /> {d.volume}%
                  </div>
                  <Badge
                    className={`${
                      d.status === "online"
                        ? "bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-50"
                        : "bg-rose-50 text-rose-700 border-rose-200 hover:bg-rose-50"
                    } border font-semibold`}
                  >
                    <span className={`w-1.5 h-1.5 rounded-full mr-1.5 ${d.status === "online" ? "bg-emerald-500" : "bg-rose-500"}`} />
                    {d.status === "online" ? "Çevrimiçi" : "Çevrimdışı"}
                  </Badge>
                </div>
              </div>
            ))}
          </div>
        </Card>

        {/* Upcoming schedules */}
        <Card className="p-6 bg-white border border-slate-200/80 shadow-sm">
          <div className="flex items-center justify-between mb-5">
            <div>
              <h2 className="font-display text-lg font-semibold text-slate-900">Yaklaşan Zamanlamalar</h2>
              <p className="text-xs text-slate-500 mt-1">Sıradaki oynatım planı</p>
            </div>
          </div>
          <div className="space-y-3">
            {schedules.slice(0, 5).map((s) => (
              <div key={s.id} className="p-3 rounded-lg bg-[#FAF9F6] border border-slate-100">
                <div className="flex items-center justify-between">
                  <div className="text-sm font-semibold text-slate-900 truncate">{s.title}</div>
                  <Badge
                    variant="outline"
                    className={`text-[10px] ${
                      s.type === "playlist"
                        ? "border-[#C5A059]/40 text-[#8b6f2f] bg-[#C5A059]/5"
                        : "border-slate-300 text-slate-700"
                    }`}
                  >
                    {s.type === "playlist" ? "Playlist" : "Anons"}
                  </Badge>
                </div>
                <div className="mt-1.5 text-xs text-slate-500 font-mono">
                  {(s.days || []).length ? s.days.join(", ") : "Her gün"} · {s.start_time}{s.end_time ? ` - ${s.end_time}` : ""}
                </div>
                <div className="mt-1 text-[11px] text-slate-400">
                  {(s.target_branch_ids || []).length || "Tüm"} şube
                </div>
              </div>
            ))}
          </div>
        </Card>
      </div>
    </div>
  );
}
