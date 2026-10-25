import { useState } from "react";
import { useAuth } from "../context/AuthContext";
import { Card } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { PasswordInput } from "../components/ui/password-input";
import { Label } from "../components/ui/label";
import { Switch } from "../components/ui/switch";
import { Separator } from "../components/ui/separator";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../components/ui/tabs";
import { Bell, Building, Shield, User } from "lucide-react";


export default function Settings() {
  const { user, isAdmin } = useAuth();
  const [notifSyncFail, setNotifSyncFail] = useState(true);
  const [notifOffline, setNotifOffline] = useState(true);
  const [notifWeekly, setNotifWeekly] = useState(false);
  const [autoSync, setAutoSync] = useState(true);



  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-tight text-slate-900">Ayarlar</h1>
        <p className="text-sm text-slate-500 mt-1">Hesap, işletme ve bildirim tercihleri</p>
        <p className="text-sm text-amber-700 mt-2" role="note">Bu ekran prototiptir. Ayar kaydetme ve parola değiştirme henüz etkin değildir.</p>
      </div>

      <Tabs defaultValue="profile" className="space-y-6">
        <TabsList className="bg-white border border-slate-200/80">
          <TabsTrigger value="profile" data-testid="settings-tab-profile"><User className="w-3.5 h-3.5 mr-1.5" />Profil</TabsTrigger>
          <TabsTrigger value="business" data-testid="settings-tab-business"><Building className="w-3.5 h-3.5 mr-1.5" />İşletme</TabsTrigger>
          <TabsTrigger value="notifications" data-testid="settings-tab-notifications"><Bell className="w-3.5 h-3.5 mr-1.5" />Bildirimler</TabsTrigger>
          <TabsTrigger value="security" data-testid="settings-tab-security"><Shield className="w-3.5 h-3.5 mr-1.5" />Güvenlik</TabsTrigger>
        </TabsList>

        <TabsContent value="profile">
          <Card className="p-6 bg-white border-slate-200/80 shadow-sm max-w-2xl">
            <h2 className="font-display text-lg font-semibold text-slate-900 mb-4">Profil Bilgileri</h2>
            <div className="space-y-4">
              <div className="grid sm:grid-cols-2 gap-4">
                <div className="space-y-2">
                  <Label>Ad Soyad</Label>
                  <Input disabled defaultValue={user?.name} data-testid="settings-name-input" />
                </div>
                <div className="space-y-2">
                  <Label>E-posta</Label>
                  <Input disabled defaultValue={user?.email} data-testid="settings-email-input" />
                </div>
              </div>
              <div className="space-y-2">
                <Label>Rol</Label>
                <Input disabled readOnly value={isAdmin ? "Xras Yönetici" : "İşletme Yöneticisi"} className="bg-slate-50" />
              </div>
              <Separator />
              <div className="flex justify-end">
                <Button disabled className="bg-[#0F172A] hover:bg-[#1E293B] text-white" data-testid="settings-profile-save-btn">
                  Kaydetme henüz etkin değil
                </Button>
              </div>
            </div>
          </Card>
        </TabsContent>

        <TabsContent value="business">
          <Card className="p-6 bg-white border-slate-200/80 shadow-sm max-w-2xl">
            <h2 className="font-display text-lg font-semibold text-slate-900 mb-4">İşletme Ayarları</h2>
            <div className="space-y-4">
              <div className="space-y-2">
                <Label>İşletme Adı</Label>
                <Input disabled defaultValue={isAdmin ? "Xras Merkezi" : "Kahve Dünyası"} />
              </div>
              <div className="grid sm:grid-cols-2 gap-4">
                <div className="space-y-2">
                  <Label>Zaman Dilimi</Label>
                  <Input disabled defaultValue="(GMT+3) İstanbul" readOnly className="bg-slate-50" />
                </div>
                <div className="space-y-2">
                  <Label>Dil</Label>
                  <Input disabled defaultValue="Türkçe" readOnly className="bg-slate-50" />
                </div>
              </div>
              <div className="flex items-center justify-between rounded-lg border border-slate-200 p-4">
                <div>
                  <div className="font-semibold text-slate-900 text-sm">Otomatik Cihaz Senkronizasyonu</div>
                  <div className="text-xs text-slate-500 mt-1">Değişiklikler tüm Windows Player cihazlarına otomatik dağıtılsın</div>
                </div>
                <Switch disabled checked={autoSync} onCheckedChange={setAutoSync} data-testid="settings-autosync-switch" />
              </div>
              <div className="flex justify-end">
                <Button disabled className="bg-[#0F172A] hover:bg-[#1E293B] text-white" data-testid="settings-business-save-btn">
                  Kaydetme henüz etkin değil
                </Button>
              </div>
            </div>
          </Card>
        </TabsContent>

        <TabsContent value="notifications">
          <Card className="p-6 bg-white border-slate-200/80 shadow-sm max-w-2xl">
            <h2 className="font-display text-lg font-semibold text-slate-900 mb-4">Bildirim Tercihleri</h2>
            <div className="space-y-3">
              <NotifRow label="Senkronizasyon hatası bildirimleri" desc="Bir cihaz senkronize olamadığında bildirim al" v={notifSyncFail} on={setNotifSyncFail} id="notif-sync" />
              <NotifRow label="Cihaz çevrimdışı uyarıları" desc="Bir cihaz 10 dakikadan uzun süre çevrimdışıysa uyar" v={notifOffline} on={setNotifOffline} id="notif-offline" />
              <NotifRow label="Haftalık özet raporu" desc="Her Pazartesi haftalık performans raporu al" v={notifWeekly} on={setNotifWeekly} id="notif-weekly" />
              <div className="flex justify-end">
                <Button disabled className="bg-[#0F172A] hover:bg-[#1E293B] text-white" data-testid="settings-notifications-save-btn">
                  Kaydetme henüz etkin değil
                </Button>
              </div>
            </div>
          </Card>
        </TabsContent>

        <TabsContent value="security">
          <Card className="p-6 bg-white border-slate-200/80 shadow-sm max-w-2xl">
            <h2 className="font-display text-lg font-semibold text-slate-900 mb-4">Güvenlik</h2>
            <div className="space-y-4">
              <div className="space-y-2">
                <Label>Mevcut Şifre</Label>
                <PasswordInput disabled aria-label="Mevcut Şifre" placeholder="••••••••" />
              </div>
              <div className="grid sm:grid-cols-2 gap-4">
                <div className="space-y-2">
                  <Label>Yeni Şifre</Label>
                  <PasswordInput disabled aria-label="Yeni Şifre" autoComplete="new-password" placeholder="••••••••" />
                </div>
                <div className="space-y-2">
                  <Label>Şifreyi Onayla</Label>
                  <PasswordInput disabled aria-label="Şifreyi Onayla" autoComplete="new-password" placeholder="••••••••" />
                </div>
              </div>
              <div className="text-xs text-slate-500 bg-slate-50 p-3 rounded-lg border border-slate-200">
                Prototip modu — şifre değişikliği gerçek bir sisteme yansımaz.
              </div>
              <div className="flex justify-end">
                <Button disabled className="bg-[#C5A059] hover:bg-[#B38F46] text-white" data-testid="settings-security-save-btn">
                  Parola değişikliği henüz etkin değil
                </Button>
              </div>
            </div>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}

function NotifRow({ label, desc, v, on, id }) {
  return (
    <div className="flex items-center justify-between rounded-lg border border-slate-200 p-4">
      <div>
        <div className="font-semibold text-slate-900 text-sm">{label}</div>
        <div className="text-xs text-slate-500 mt-1">{desc}</div>
      </div>
      <Switch disabled checked={v} onCheckedChange={on} data-testid={`settings-switch-${id}`} />
    </div>
  );
}
