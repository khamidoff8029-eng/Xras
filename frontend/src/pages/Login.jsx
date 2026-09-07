import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Checkbox } from "../components/ui/checkbox";
import { toast } from "sonner";
import { ShieldCheck, Music4, Loader2 } from "lucide-react";

function fmtErr(detail) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((e) => e?.msg || "").filter(Boolean).join(" ");
  return "Giriş başarısız";
}

export default function Login() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [remember, setRemember] = useState(true);
  const [loading, setLoading] = useState(false);
  const { login } = useAuth();
  const navigate = useNavigate();

  const submit = async (e) => {
    e.preventDefault();
    setLoading(true);
    try {
      const res = await api.post("/auth/login", { email, password });
      login(res.data.access_token, res.data.user);
      toast.success(`Hoş geldiniz, ${res.data.user.name}`);
      navigate("/");
    } catch (err) {
      toast.error(fmtErr(err?.response?.data?.detail) || "Giriş başarısız");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#0F172A] flex items-center justify-center p-4 relative overflow-hidden">
      <div className="absolute inset-0 opacity-40">
        <div className="absolute -top-40 -left-40 w-[500px] h-[500px] rounded-full bg-[#C5A059]/10 blur-3xl" />
        <div className="absolute -bottom-40 -right-40 w-[600px] h-[600px] rounded-full bg-[#1E293B]/60 blur-3xl" />
      </div>
      <div className="grain-overlay" />

      <div className="relative z-10 w-full max-w-5xl grid lg:grid-cols-2 gap-8 items-center">
        <div className="hidden lg:block text-white space-y-8 pr-8">
          <div className="flex items-center gap-3">
            <div className="w-12 h-12 rounded-xl bg-[#C5A059] text-[#0F172A] flex items-center justify-center font-extrabold text-2xl shadow-lg shadow-[#C5A059]/30">
              X
            </div>
            <div>
              <div className="font-display text-3xl font-bold tracking-tight">Xras</div>
              <div className="text-xs uppercase tracking-[0.2em] text-[#C5A059]">Portal</div>
            </div>
          </div>
          <div>
            <h1 className="font-display text-4xl xl:text-5xl font-bold leading-tight tracking-tight">
              Merkezi Müzik ve <br />
              <span className="text-[#C5A059]">Anons Yönetim Sistemi</span>
            </h1>
            <p className="mt-5 text-slate-300 text-base leading-relaxed max-w-md">
              Tüm şubelerinizi, cihazlarınızı ve içeriklerinizi tek panelden yönetin.
              Windows Player cihazları için canlı senkronizasyon, çalma listeleri ve zamanlanmış anonslar.
            </p>
          </div>
          <div className="flex items-center gap-6 pt-4">
            <div className="flex items-center gap-2 text-sm text-slate-300">
              <Music4 className="w-4 h-4 text-[#C5A059]" />
              <span>Çalma listeleri</span>
            </div>
            <div className="flex items-center gap-2 text-sm text-slate-300">
              <ShieldCheck className="w-4 h-4 text-[#C5A059]" />
              <span>Rol tabanlı erişim</span>
            </div>
          </div>
          <div className="flex items-center gap-3 pt-2">
            <div className="flex items-end gap-1 h-6">
              <span className="eq-bar" />
              <span className="eq-bar" />
              <span className="eq-bar" />
              <span className="eq-bar" />
            </div>
            <span className="text-xs text-slate-400 font-mono uppercase tracking-widest">Canlı yayın hazır</span>
          </div>
        </div>

        <div className="w-full max-w-md mx-auto lg:mx-0 bg-white rounded-2xl shadow-2xl p-8 sm:p-10 border border-slate-200 z-10">
          <div className="lg:hidden flex items-center gap-3 mb-6">
            <div className="w-11 h-11 rounded-xl bg-[#C5A059] text-[#0F172A] flex items-center justify-center font-extrabold text-xl">
              X
            </div>
            <div className="font-display text-2xl font-bold text-slate-900">Xras</div>
          </div>
          <div className="mb-6">
            <h2 className="font-display text-2xl font-bold text-slate-900 tracking-tight">Xras Portal Girişi</h2>
            <p className="text-sm text-slate-500 mt-1">İşletmeniz için merkezi ses ve duyuru kontrolü</p>
          </div>

          <form className="space-y-5" onSubmit={submit} data-testid="login-form">
            <div className="space-y-2">
              <Label htmlFor="email">E-posta Adresi</Label>
              <Input
                id="email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="ornek@sirket.com"
                data-testid="login-email-input"
                required
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="password">Şifre</Label>
              <Input
                id="password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                data-testid="login-password-input"
                required
              />
            </div>
            <div className="flex items-center justify-between">
              <label className="flex items-center gap-2 text-sm text-slate-600">
                <Checkbox checked={remember} onCheckedChange={setRemember} data-testid="remember-me-checkbox" />
                Beni Hatırla
              </label>
              <button type="button" className="text-sm text-[#8b6f2f] hover:text-[#C5A059] font-medium" data-testid="forgot-password-link">
                Şifremi Unuttum
              </button>
            </div>
            <Button
              type="submit"
              disabled={loading}
              data-testid="login-submit-button"
              className="w-full h-11 bg-[#C5A059] hover:bg-[#B38F46] text-white font-semibold text-sm tracking-wide shadow-lg shadow-[#C5A059]/20"
            >
              {loading ? <Loader2 className="w-4 h-4 animate-spin mr-2" /> : null}
              Giriş Yap
            </Button>
          </form>
        </div>
      </div>
    </div>
  );
}
