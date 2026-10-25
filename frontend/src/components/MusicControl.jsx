import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { Button } from "./ui/button";
import { errMsg } from "./FormDialog";

export default function MusicControl({ device, refresh }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [volume, setVolume] = useState(null);
  const command = device.music_command;
  // Release the submitted draft once the Player has answered, so a later
  // change from another panel or the device's local slider remains visible.
  useEffect(() => {
    if (command?.action === "volume" && ["applied", "failed"].includes(command.status)) setVolume(null);
  }, [command?.id, command?.action, command?.status]);
  const expired = command && Date.parse(command.expires_at) <= Date.now();
  const waiting = command && ["pending", "dispatched"].includes(command.status) && !expired;
  const disabled = busy || waiting || device.status !== "online" || !device.activated || device.music_control_version !== 1;
  const send = async (action) => {
    setBusy(true); setError("");
    try {
      await api.post(`/devices/${device.id}/music`, { action, ...(action === "volume" ? { volume: volume ?? device.reported_volume ?? device.volume ?? 50 } : {}) });
      refresh();
    } catch (e) { setError(errMsg(e)); }
    finally { setBusy(false); }
  };
  const state = { pending: "Komut bekliyor", dispatched: "Player onayı bekleniyor", applied: "Uygulandı", failed: "Uygulanamadı" };
  return <div className="rounded-lg border border-[#C5A059]/30 bg-[#FAF9F6] p-3 space-y-2 min-w-[260px] text-[#0F172A]" aria-label={`${device.name} müzik kontrolü`}>
    <p className="text-xs">Liste: {device.active_playlist_name || "—"}</p>
    <p className="text-sm font-medium">{device.current_track_title || "—"} {device.current_track_artist ? `· ${device.current_track_artist}` : ""}</p>
    <p className="text-xs">Sıradaki: {device.next_track_title || "—"}</p>
    <p className="text-xs">{device.status === "online" ? "Çevrimiçi" : "Çevrimdışı"} · {({ playing: "Çalıyor", paused: "Duraklatıldı", stopped: "Durduruldu", idle: "Bekliyor", retrying: "Tekrar deneniyor", error: "Hata" })[device.playback_state] || "—"}</p>
    {device.music_control_version !== 1 && <p className="text-xs">Player müzik kontrol güncellemesi gerekli</p>}
    <div className="flex gap-1 flex-wrap">
      {[["previous", "Önceki"], ["play", "Çal"], ["pause", "Duraklat"], ["next", "Sonraki"]].map(([action, label]) => <Button key={action} size="sm" variant="outline" disabled={disabled} onClick={() => send(action)}>{label}</Button>)}
    </div>
    <div className="flex items-center gap-2">
      <input aria-label="Müzik ses seviyesi" type="range" min="0" max="100" disabled={disabled} value={volume ?? device.reported_volume ?? device.volume ?? 50} onChange={(e) => setVolume(Number(e.target.value))} />
      <Button size="sm" variant="outline" disabled={disabled} onClick={() => send("volume")}>Ses {volume ?? device.reported_volume ?? device.volume ?? 50}%</Button>
    </div>
    <p className="text-xs">Player sesi: {Number.isInteger(device.reported_volume) ? `${device.reported_volume}%` : "—"}</p>
    <p role="status" className="text-xs">{command ? (expired && ["pending", "dispatched"].includes(command.status) ? "Süre doldu; sonuç doğrulanamadı" : state[command.status]) : "Komut yok"}</p>
    {error && <p role="alert" className="text-xs text-rose-700">{error}</p>}
  </div>;
}
