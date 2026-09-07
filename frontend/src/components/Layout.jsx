import { useState } from "react";
import { Outlet, NavLink, useNavigate, useLocation } from "react-router-dom";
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
} from "lucide-react";
import { Sheet, SheetContent, SheetTrigger } from "./ui/sheet";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Avatar, AvatarFallback } from "./ui/avatar";
import { Badge } from "./ui/badge";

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

function SidebarInner({ onNavigate }) {
  const { user, logout, isAdmin } = useAuth();
  const navigate = useNavigate();

  const items = NAV.filter((n) => !n.adminOnly || isAdmin);

  return (
    <div className="h-full flex flex-col bg-[#0F172A] text-slate-100">
      <div className="px-6 py-6 border-b border-slate-800 flex items-center gap-3">
        <div className="w-10 h-10 rounded-xl bg-[#C5A059] text-[#0F172A] flex items-center justify-center font-extrabold text-lg shadow-lg shadow-[#C5A059]/20">
          X
        </div>
        <div>
          <div className="font-display text-xl font-bold tracking-tight text-white">Xras</div>
          <div className="text-[10px] uppercase tracking-widest text-slate-400">Merkezi Ses Yönetimi</div>
        </div>
      </div>

      <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-1" data-testid="sidebar-navigation">
        {items.map(({ to, label, icon: Icon, testid, exact }) => (
          <NavLink
            key={to}
            to={to}
            end={exact}
            onClick={onNavigate}
            data-testid={testid}
            className={({ isActive }) =>
              `flex items-center gap-3 px-4 py-3 rounded-lg text-sm font-medium transition-all duration-200 ${
                isActive
                  ? "bg-slate-800/80 text-[#C5A059] border-l-2 border-[#C5A059]"
                  : "text-slate-300 hover:bg-slate-800/50 hover:text-white"
              }`
            }
          >
            <Icon className="w-[18px] h-[18px]" />
            <span className="truncate">{label}</span>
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
          <div className="min-w-0">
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
          <LogOut className="w-4 h-4 mr-2" /> Çıkış Yap
        </Button>
      </div>
    </div>
  );
}

export default function Layout() {
  const [open, setOpen] = useState(false);
  const location = useLocation();
  const currentLabel = NAV.find((n) => (n.exact ? n.to === location.pathname : location.pathname.startsWith(n.to)))?.label || "Panel";
  const { isAdmin } = useAuth();

  return (
    <div className="min-h-screen bg-[#FAF9F6]">
      {/* Desktop sidebar */}
      <aside className="hidden lg:flex fixed left-0 top-0 bottom-0 w-72 z-40">
        <SidebarInner />
      </aside>

      {/* Mobile drawer */}
      <div className="lg:hidden">
        <Sheet open={open} onOpenChange={setOpen}>
          <SheetContent side="left" className="p-0 w-72 bg-[#0F172A] border-none">
            <SidebarInner onNavigate={() => setOpen(false)} />
          </SheetContent>
        </Sheet>
      </div>

      <div className="lg:pl-72 min-h-screen flex flex-col">
        {/* Top bar */}
        <header className="sticky top-0 z-30 h-16 bg-[#FAF9F6]/85 backdrop-blur-md border-b border-slate-200/80 px-4 sm:px-6 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Sheet open={open} onOpenChange={setOpen}>
              <SheetTrigger asChild>
                <Button variant="ghost" size="icon" className="lg:hidden" data-testid="mobile-menu-button">
                  {open ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
                </Button>
              </SheetTrigger>
            </Sheet>
            <div>
              <div className="text-[11px] uppercase tracking-widest text-slate-500 hidden sm:block">Xras Portal</div>
              <div className="font-display text-lg font-semibold text-slate-900">{currentLabel}</div>
            </div>
          </div>

          <div className="flex items-center gap-2 sm:gap-3">
            <div className="relative hidden md:block">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <Input
                data-testid="search-input"
                placeholder="Şube, cihaz veya müşteri ara..."
                className="pl-9 w-72 bg-white border-slate-200"
              />
            </div>
            <Button variant="ghost" size="icon" className="relative" data-testid="notifications-button">
              <Bell className="w-5 h-5 text-slate-700" />
              <span className="absolute top-2 right-2 w-2 h-2 rounded-full bg-[#C5A059] gold-pulse"></span>
            </Button>
            <Badge className="hidden sm:inline-flex bg-[#C5A059]/10 text-[#8b6f2f] border border-[#C5A059]/30 hover:bg-[#C5A059]/15">
              {isAdmin ? "Xras Yönetim" : "İşletme Görünümü"}
            </Badge>
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-[1400px] w-full mx-auto">
          <Outlet />
        </main>

        <footer className="px-6 py-4 text-center text-xs text-slate-400 border-t border-slate-200/60">
          © 2026 Xras · Prototip — Örnek verilerle çalışmaktadır.
        </footer>
      </div>
    </div>
  );
}
