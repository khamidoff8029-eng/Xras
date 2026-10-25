import { useEffect, useRef, useState } from "react";
import { api, getList } from "../lib/api";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "./ui/dialog";
import { Button } from "./ui/button";
import { PasswordInput } from "./ui/password-input";
import { Label } from "./ui/label";
import { errMsg } from "./FormDialog";
import { toast } from "sonner";

export default function ManagerPasswordDialog({ customer, onClose }) {
  const [managers, setManagers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [managerId, setManagerId] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const busyRef = useRef(false);

  useEffect(() => {
    let live = true;
    getList(`/customers/${encodeURIComponent(customer.id)}/managers`).then(({ data }) => {
      if (!live) return;
      setManagers(data);
      if (data.length === 1) setManagerId(data[0].id);
    }).catch(() => { if (live) setLoadError(true); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [customer.id]);

  const submit = async (event) => {
    event.preventDefault();
    if (busyRef.current) return;
    setError("");
    if (!managers.some((manager) => manager.id === managerId)) {
      setError("Şifresi değiştirilecek yönetici hesabını seçin."); return;
    }
    if ([...password].length < 8 || !password.trim() || new TextEncoder().encode(password).length > 72) {
      setError("Şifre en az 8 karakter, UTF-8 olarak en fazla 72 byte olmalı ve yalnız boşluk içermemeli."); return;
    }
    if (password !== confirmation) { setError("Şifreler eşleşmiyor."); return; }
    busyRef.current = true;
    setBusy(true);
    try {
      await api.patch(`/users/${encodeURIComponent(managerId)}`, { password });
      setPassword(""); setConfirmation("");
      toast.success("Yönetici şifresi değiştirildi. Önceki oturumlar geçersiz kılındı.");
      onClose();
    } catch (failure) {
      setPassword(""); setConfirmation("");
      setError(errMsg(failure));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busyRef.current) onClose(); }}>
      <DialogContent data-testid="manager-password-dialog">
        <DialogHeader><DialogTitle>Yönetici Şifresini Değiştir</DialogTitle></DialogHeader>
        <p className="text-sm text-slate-600">{customer.name} — Yeni şifre kaydedildiğinde bu yöneticinin mevcut oturumları geçersiz olur. Hesabın aktiflik durumu değişmez.</p>
        {loading ? <p>Yönetici hesapları yükleniyor…</p> : loadError ? (
          <p role="alert">Yönetici hesapları yüklenemedi. Pencereyi kapatıp yeniden deneyin.</p>
        ) : managers.length === 0 ? (
          <p>Bu müşteriye bağlı yönetici hesabı yok. Yeni Yönetici bölümünden hesap oluşturabilirsiniz.</p>
        ) : (
          <form onSubmit={submit} className="space-y-4" autoComplete="off">
            <div className="space-y-2">
              <Label htmlFor="password-manager">Yönetici hesabı</Label>
              <select id="password-manager" value={managerId} disabled={busy}
                className="w-full rounded-md border border-slate-200 p-2 text-sm"
                data-testid="password-manager" onChange={(event) => {
                  setManagerId(event.target.value); setPassword(""); setConfirmation(""); setError("");
                }}>
                <option value="">Yönetici seçin</option>
                {managers.map((manager) => <option key={manager.id} value={manager.id}>
                  {manager.name} — {manager.email}{manager.active === false ? " (Pasif)" : ""}
                </option>)}
              </select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="manager-new-password">Yeni şifre</Label>
              <PasswordInput id="manager-new-password" type="password" autoComplete="new-password" disabled={busy}
                value={password} onChange={(event) => setPassword(event.target.value)} data-testid="manager-new-password" />
            </div>
            <div className="space-y-2">
              <Label htmlFor="manager-confirm-password">Yeni şifre (tekrar)</Label>
              <PasswordInput id="manager-confirm-password" type="password" autoComplete="new-password" disabled={busy}
                value={confirmation} onChange={(event) => setConfirmation(event.target.value)} data-testid="manager-confirm-password" />
            </div>
            {error && <p role="alert" className="text-sm text-rose-600">{error}</p>}
            <DialogFooter>
              <Button type="button" variant="ghost" disabled={busy} onClick={onClose}>İptal</Button>
              <Button type="submit" disabled={busy || !managerId} data-testid="manager-password-save">
                {busy ? "Kaydediliyor…" : "Şifreyi Değiştir"}
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
