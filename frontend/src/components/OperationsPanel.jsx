import { useState } from "react";
import { api } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { usePolling } from "../hooks/usePolling";
import { Card } from "./ui/card";
import { Button } from "./ui/button";

const statusText = { sent: "Gönderildi; cihaz onayı bekleniyor", prepared: "Cihaz hazırlıyor", started: "Başladı",
  completed: "Tamamlandı (cihaz onayı)", retryable: "Başlamadan başarısız; sınırlı tekrar bekleniyor",
  failed: "Başarısız", uncertain: "Sonuç belirsiz; otomatik tekrar yok", expired: "Süresi doldu; teslim edilmedi",
  unavailable: "Geçmiş sonuç saklama süresi doldu; doğrulanamıyor" };
const actionText = {
  create_customer: "Müşteri oluşturma", update_customer: "Müşteri güncelleme", delete_customer: "Müşteri silme",
  create_manager: "Yönetici oluşturma", update_user: "Kullanıcı güncelleme",
  create_branch: "Şube oluşturma", update_branch: "Şube güncelleme", delete_branch: "Şube silme",
  create_device: "Cihaz oluşturma", update_device: "Cihaz güncelleme", delete_device: "Cihaz silme",
  rotate_device_key: "Cihaz anahtarı yenileme", configure_emergency: "Acil anons politikası güncelleme",
  create_track: "Müzik oluşturma", upload_track: "Müzik yükleme", delete_track: "Müzik silme",
  create_playlist: "Playlist oluşturma", update_playlist: "Playlist güncelleme", delete_playlist: "Playlist silme",
  create_announcement: "Anons oluşturma", upload_announcement_audio: "Anons sesi yükleme",
  update_announcement: "Anons güncelleme", delete_announcement: "Anons silme", broadcast_announcement: "Anons yayınlama",
  create_schedule: "Zamanlama oluşturma", update_schedule: "Zamanlama güncelleme", delete_schedule: "Zamanlama silme",
};

export function OperationAlerts({ operation }) {
  if (!operation) return null;
  const failed = Object.entries(operation.health?.checks || {}).filter(([, ok]) => !ok).map(([name]) => ({
    database: "Veritabanı", storage: "Ses dosyası erişimi", config: "Yapılandırma", transactions: "Güvenli veritabanı işlemleri",
  }[name] || "Servis"));
  return <Card className="p-5 space-y-3" data-testid="operation-alerts">
    <h2 className="font-semibold">Sistem bildirimleri</h2>
    {failed.length > 0 && <p role="alert" className="text-sm text-rose-700">Kontrol başarısız: {failed.join(", ")}</p>}
    {(operation.alerts || []).slice(0, 20).map(a => <p key={a.id} role="status" className="text-sm text-amber-800">
      {a.name || a.device_id}: {a.kind === "device_offline" ? "Cihazdan bağlantı bilgisi alınamıyor" :
        a.kind === "audit_pending" ? "Sonucu doğrulanamayan yönetim işlemi var" :
        a.kind === "playback_error" ? "Oynatma hatası: " + a.error_code : "Anons: " + (statusText[a.status] || a.status)}
    </p>)}
    {!failed.length && !operation.alerts?.length && <p className="text-sm text-slate-500">Aktif uyarı yok.</p>}
    {(operation.truncated || operation.alerts?.length > 20) && <p className="text-sm text-amber-800">Bu görünüm sınırlıdır; cihaz ve anons ayrıntılarını da kontrol edin.</p>}
  </Card>;
}

export function AuditHistory() {
  const { token } = useAuth();
  const [open, setOpen] = useState(false);
  const state = usePolling(async signal => open ? (await api.get("/operations/audit", { params: { limit: 20 }, signal })).data : [], token + ":" + open, 30000);
  return <Card className="p-5">
    <Button variant="outline" onClick={() => setOpen(!open)}>İşlem geçmişi {open ? "gizle" : "göster"}</Button>
    {open && <div className="mt-3 text-sm space-y-2" data-testid="audit-history">
      {state.error && <p role="alert">{state.error}</p>}
      {state.data?.map((r, index) => <p key={index}>{r.created_at} · {actionText[r.action] || "Yönetim işlemi"} · {r.resource_id || "—"} · {
        ({ success: "Başarılı", failed: "Başarısız", pending: "Sonuç doğrulanamadı", uncertain: "Sonuç belirsiz; işlem tekrarlanmadı" })[r.outcome] || "Bilinmiyor"}</p>)}
      {state.data?.length === 0 && <p>Henüz işlem kaydı yok.</p>}
    </div>}
  </Card>;
}

export function DeliveryHistory({ announcementId, devices }) {
  const { token } = useAuth();
  const [offset, setOffset] = useState(0);
  const state = usePolling(async signal => (await api.get(`/announcements/${announcementId}/deliveries`, {
    signal, params: { limit: 20, offset },
  })).data, token + ":" + announcementId + ":" + offset, 10000);
  const latest = state.data?.latest_publication;
  const snapshotIds = new Set((latest?.rows || []).map(r => r.id));
  const rows = [...(latest?.rows || []), ...(state.data?.records || []).filter(r => !snapshotIds.has(r.id))];
  return <div className="mt-3 border-t pt-3 text-xs space-y-2" data-testid={`delivery-history-${announcementId}`}>
    <p className="font-semibold">{latest ? "Son manuel yayın ve diğer teslimatlar" : "Cihaz teslimat geçmişi"}</p>
    <p className="text-slate-500">Gönderildi, sesin çaldığı anlamına gelmez. Yalnız cihaz onayı tamamlanmayı doğrular.</p>
    {state.error && <p role="alert" className="text-rose-700">{state.error}</p>}
    {rows.map(r => <p key={r.id}>{devices.find(d => d.id === r.device_id)?.name || r.device_id}: {statusText[r.status] || "Bilinmiyor"}
      {r.attempts > 0 && ` · ${r.attempts}/3 deneme`}</p>)}
    {state.data && !rows.length && <p>Teslimat kaydı yok; geçmiş yayın sonucu doğrulanamaz.</p>}
    <div className="flex gap-2">
      <Button size="sm" variant="outline" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 20))}>Önceki</Button>
      <Button size="sm" variant="outline" disabled={!(latest && offset + 20 < latest.total) && (state.data?.records?.length || 0) < 20} onClick={() => setOffset(offset + 20)}>Sonraki</Button>
    </div>
    <p className="text-slate-500">Başlamadan başarısız denemeler süre içinde otomatik ve en fazla 3 kez yapılır. Başlamış/belirsiz olay tekrar oynatılmaz.</p>
  </div>;
}
