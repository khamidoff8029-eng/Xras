import { useState } from "react";
import { Outlet, NavLink, Link, useNavigate, useLocation } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import {
  LayoutDashboard,
  Users,
  Building2,
  MonitorSpeaker,
  ListMusic,
  Megaphone,
  CalendarClock,
  Settings,
  LogOut,
  Menu,
  X,
  Search,
  Bell,
  ShieldCheck,
  Pin,
  PinOff,
} from "lucide-react";
import { Sheet, SheetContent, SheetTrigger, SheetTitle } from "./ui/sheet";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Avatar, AvatarFallback } from "./ui/avatar";


const NAV = [
  { to: "/", label: "Panel", icon: LayoutDashboard, testid: "nav-dashboard", exact: true },
  { to: "/musteriler", label: "Müşteriler & Yöneticiler", icon: Users, testid: "nav-customers", adminOnly: true },
  { to: "/subeler", label: "Şubeler", icon: Building2, testid: "nav-branches" },
  { to: "/cihazlar", label: "Windows Oyuncuları", icon: MonitorSpeaker, testid: "nav-devices" },
  { to: "/muzik", label: "Müzik & Çalma Listeleri", icon: ListMusic, testid: "nav-music" },
  { to: "/anonslar", label: "Anonslar", icon: Megaphone, testid: "nav-announcements" },
  { to: "/zamanlama", label: "Zamanlama & Takvim", icon: CalendarClock, testid: "nav-scheduling" },
  { to: "/ayarlar", label: "Ayarlar", icon: Settings, testid: "nav-settings" },
];

function SidebarInner({ onNavigate, pinned, onPin, desktop = false }) {
  const { user, logout, isAdmin } = useAuth();
  const navigate = useNavigate();

  const items = NAV.filter((n) => !n.adminOnly || isAdmin);

  return (
    <div className="xras-sidebar-inner h-full flex flex-col text-slate-100">
      <div className="xras-brand px-4 py-6 border-b border-white/10 flex items-center gap-3">
        <div className="w-10 h-10 rounded-xl bg-[#C5A059] text-[#0F172A] flex items-center justify-center font-extrabold text-lg shadow-lg shadow-[#C5A059]/20">
          X
        </div>
        <div className="xras-nav-copy">
          <div className="font-display text-xl font-bold tracking-tight text-white">XRAS</div>
          <div className="text-[10px] uppercase tracking-widest text-slate-400">Merkezi Ses Yönetimi</div>
        </div>
      </div>

      {desktop && <Button variant="ghost" data-testid="sidebar-pin" aria-label={pinned ? "Menüyü serbest bırak" : "Menüyü sabitle"} aria-pressed={pinned} onClick={onPin} className="xras-pin text-[#C5A059] hover:bg-white/10 hover:text-white">{pinned ? <PinOff size={18} /> : <Pin size={18} />}<span className="xras-nav-copy">{pinned ? "Serbest bırak" : "Menüyü sabitle"}</span></Button>}
      <nav aria-label="Ana menü" className="flex-1 overflow-y-auto px-3 py-4 space-y-1" data-testid="sidebar-navigation">
        {items.map(({ to, label, icon: Icon, testid, exact }) => (
          <NavLink
            key={to}
            to={to}
            end={exact}
            onClick={onNavigate}
            data-testid={testid}
            aria-label={label}
            title={label}
            className={({ isActive }) =>
              `flex items-center gap-3 px-4 py-3 rounded-lg text-sm font-medium transition-all duration-200 ${
                isActive
                  ? "bg-slate-800/80 text-[#C5A059] border-l-2 border-[#C5A059]"
                  : "text-slate-300 hover:bg-slate-800/50 hover:text-white"
              }`
            }
          >
            <Icon strokeWidth={1.5} className="w-[18px] h-[18px] shrink-0" />
            <span className="xras-nav-copy truncate">{label}</span>
          </NavLink>
        ))}
      </nav>

      <div className="px-4 py-4 border-t border-slate-800">
        <div className="flex items-center gap-3 mb-3 px-2">
          <Avatar className="w-9 h-9 border border-slate-700">
            <AvatarFallback className="bg-[#C5A059]/10 text-[#C5A059] text-xs font-semibold">
              {user?.name?.split(" ").map((s) => s[0]).join("").slice(0, 2) || "XR"}
            </AvatarFallback>
          </Avatar>
          <div className="xras-nav-copy min-w-0">
            <div className="text-sm font-semibold text-white truncate">{user?.name}</div>
            <div className="text-[11px] text-slate-400 truncate flex items-center gap-1">
              <ShieldCheck className="w-3 h-3" />
              {isAdmin ? "Xras Admin" : "Yönetici"}
            </div>
          </div>
        </div>
        <Button
          variant="ghost"
          data-testid="logout-button"
          onClick={() => {
            logout();
            navigate("/giris");
          }}
          className="w-full justify-start text-slate-300 hover:text-white hover:bg-slate-800/60"
        >
          <LogOut className="w-4 h-4 shrink-0" /><span className="xras-nav-copy">Çıkış Yap</span>
        </Button>
      </div>
    </div>
  );
}

export default function Layout() {
  const [open, setOpen] = useState(false);
  const [dashboardSearch, setDashboardSearch] = useState("");
  const [pinned, setPinned] = useState(() => { try { return localStorage.getItem("xras_sidebar_pinned") === "true"; } catch { return false; } });
  const togglePin = () => setPinned(previous => { const next = !previous; try { localStorage.setItem("xras_sidebar_pinned", String(next)); } catch {} return next; });
  const location = useLocation();
  const currentLabel = NAV.find((n) => (n.exact ? n.to === location.pathname : location.pathname.startsWith(n.to)))?.label || "Panel";
  const { isAdmin, user } = useAuth();

  return (
    <div className={`xras-shell min-h-screen ${pinned ? "is-pinned" : ""}`}>
      {/* Desktop sidebar */}
      <aside data-testid="desktop-sidebar" className="xras-sidebar hidden lg:flex fixed left-0 top-0 bottom-0 z-40">
        <SidebarInner desktop pinned={pinned} onPin={togglePin} />
      </aside>

      {/* Mobile drawer */}
      <div className="lg:hidden">
        <Sheet open={open} onOpenChange={setOpen}>
          <SheetContent side="left" aria-describedby={undefined} className="xras-mobile-sidebar p-0 w-72 bg-black border-white/10">
            <SheetTitle className="sr-only">XRAS menü</SheetTitle><SidebarInner onNavigate={() => setOpen(false)} />
          </SheetContent>
        </Sheet>
      </div>

      <div className="xras-workspace min-h-screen flex flex-col">
        {/* Top bar */}
        <header className="sticky top-0 z-30 h-16 bg-black/90 backdrop-blur-md border-b border-white/10 px-4 sm:px-6 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Sheet open={open} onOpenChange={setOpen}>
              <SheetTrigger asChild>
                <Button variant="ghost" size="icon" aria-label="Menüyü aç" aria-expanded={open} className="lg:hidden text-white hover:bg-white/10 hover:text-white" data-testid="mobile-menu-button">
                  {open ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
                </Button>
              </SheetTrigger>
            </Sheet>
            <div className="lg:hidden">
              <div className="text-[11px] uppercase tracking-widest text-slate-500 hidden sm:block">Xras Portal</div>
              <div className="font-display text-lg font-semibold text-white">{currentLabel}</div>
            </div>
          </div>

          <div className="flex flex-1 items-center gap-3 sm:gap-5">
            <div className="relative hidden md:block flex-1 max-w-2xl mr-auto">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <Input
                data-testid="search-input"
                placeholder="Cihaz, şube veya parça ara..."
                aria-label="Dashboard arama"
                disabled={location.pathname !== "/"}
                value={dashboardSearch}
                onChange={e => setDashboardSearch(e.target.value)}
                className="pl-9 w-full bg-[#1c1c1e] text-white border-white/10"
              />
            </div>
            <Link to="/anonslar" aria-label="Anons yönetimine git" className="ml-auto p-2 text-slate-300 hover:text-[#C5A059]"><Bell className="w-5 h-5" /></Link>
            <div className="hidden sm:flex items-center gap-3 text-white"><Avatar className="w-9 h-9 border border-[#C5A059]/40"><AvatarFallback className="bg-[#29251c] text-[#C5A059]">{user?.name?.slice(0, 1) || "X"}</AvatarFallback></Avatar><div><div className="text-xs font-semibold">{user?.name}</div><div className="text-[10px] text-slate-400 mt-1">{isAdmin ? "XRAS Yönetici" : "Yönetici"}</div></div></div>
          </div>
        </header>

        <main className="xras-main flex-1 p-4 sm:p-6 lg:p-8 max-w-[1400px] w-full mx-auto">
          <Outlet context={{ dashboardSearch }} />
        </main>

        <footer className="px-6 py-4 text-center text-xs text-slate-400 border-t border-white/10">
          © 2026 XRAS · Merkezi Ses Yönetimi
        </footer>
      </div>
    </div>
  );
}
