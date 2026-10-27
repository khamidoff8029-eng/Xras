import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { Button } from "./ui/button";
import { errMsg } from "./FormDialog";
import { useAuth } from "../context/AuthContext";
import { watchMusicCommand } from "../lib/musicCommandObserver";
import TransitionStatus from './TransitionStatus';

export default function MusicControl({ device, refresh }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [volume, setVolume] = useState(null);
  const [submitted, setSubmitted] = useState(null);
  const [trackingError, setTrackingError] = useState("");
  const { token } = useAuth();
  const scope = `${token}:${device.id}`;
  const lifecycle = useRef(null);
  const sending = useRef(false);
  const local = submitted?.scope === scope ? submitted : null;
  const remote = device.music_command;
  const [observed, setObserved] = useState(null);
  // A delayed fleet response may contain the previous command. Compare server
  // deadlines before treating a different command ID as a newer submission.
  const replaced = remote && local && remote.id !== local.command.id
    && Date.parse(remote.expires_at) > Date.parse(local.command.expires_at);
  const command = replaced ? remote : (remote && remote.id === local?.command.id && ["applied", "failed"].includes(remote.status)
    ? remote : local?.command || remote);
  useEffect(() => {
    const session = { active: true, controller: null, cancelWatch: null };
    lifecycle.current = session;
    sending.current = false;
    setBusy(false); setSubmitted(null); setError(""); setTrackingError(""); setObserved(null);
    return () => { session.active = false; session.controller?.abort(); session.cancelWatch?.(); };
  }, [scope]);
  // Release the submitted draft once the Player has answered, so a later
  // change from another panel or the device's local slider remains visible.
  useEffect(() => {
    if (["applied", "failed"].includes(command?.status)) setTrackingError("");
    if (command?.action === "volume" && ["applied", "failed"].includes(command.status)) setVolume(null);
  }, [command?.id, command?.action, command?.status]);
  const expired = command && Date.parse(command.expires_at) <= Date.now();
  const waiting = command && ["pending", "dispatched"].includes(command.status) && !expired;
  const interruptible = (observed || device).playback_progress?.transition_protocol === 1 && ['next','previous'].includes(command?.action);
  const disabled = busy || (waiting && !interruptible) || device.status !== "online" || !device.activated || device.music_control_version !== 1;
  const send = async (action) => {
    if (sending.current || disabled) return;
    const session = lifecycle.current;
    sending.current = true;
    session.controller = new AbortController();
    setBusy(true); setError(""); setTrackingError("");
    try {
      const { data } = await api.post(`/devices/${device.id}/music`, { action, ...(action === "volume" ? { volume: volume ?? device.reported_volume ?? device.volume ?? 50 } : {}) },
        { signal: session.controller.signal, timeout: 10000 });
      if (!session.active) return;
      if (!data?.id || data.action !== action || data.status !== "pending" || !Number.isFinite(Date.parse(data.expires_at))) {
        throw new Error("Komut kabul yanıtı doğrulanamadı; otomatik tekrar gönderilmedi.");
      }
      setSubmitted({ scope, command: data });
      session.cancelWatch?.();
      session.cancelWatch = watchMusicCommand({ deviceId: device.id, command: data, token,
        onUpdate: row => {
          if (!session.active) return;
          setTrackingError("");
          setObserved(row);
          setSubmitted(previous => previous?.command.id === data.id
            ? { ...previous, command: row.music_command } : previous);
        },
        onError: message => { if (session.active) setTrackingError(message); },
      });
    } catch (e) { if (session.active) setError(errMsg(e)); }
    finally { if (session.active) { sending.current = false; setBusy(false); } }
  };
  const state = { pending: "Komut bekliyor — sunucu kabul etti; Player onayı bekleniyor", dispatched: "Player onayı bekleniyor", applied: "Uygulandı — Player onayladı", failed: "Uygulanamadı — Player hata bildirdi" };
  const confirmation = command?.status === "applied" && device.status === "online" && !trackingError && !error && !busy
    ? ({ pause: "Duraklatıldı (Player komut onayı)", play: "Devam komutu uygulandı (Player onayı); ses durumu telemetriden doğrulanır" })[command.action] : null;
  return <div className="rounded-lg border border-[#C5A059]/30 bg-[#FAF9F6] p-3 space-y-2 min-w-[260px] text-[#0F172A]" aria-label={`${device.name} müzik kontrolü`}>
    <p className="text-xs">Liste: {device.active_playlist_name || "—"}</p>
    <p className="text-sm font-medium">{device.current_track_title || "—"} {device.current_track_artist ? `· ${device.current_track_artist}` : ""}</p>
    <p className="text-xs">Sıradaki: {device.next_track_title || "—"}</p>
    <TransitionStatus device={observed || device} />
    {device.playback_progress?.program_status && <p className="text-xs">Son program bildirimi: {device.playback_progress.program_status}</p>}
    <p className="text-xs" data-testid={`music-telemetry-${device.id}`}>Son oynatma telemetrisi: {device.status === "online" ? "Çevrimiçi" : "Çevrimdışı"} · {device.status === "online" ? ({ playing: "Çalıyor", paused: "Duraklatıldı", stopped: "Durduruldu", idle: "Bekliyor", retrying: "Tekrar deneniyor", error: "Hata" })[device.playback_state] || "—" : "—"}</p>
    {confirmation && <p className="text-xs" data-testid={`music-confirmation-${device.id}`}>{confirmation}</p>}
    {device.music_control_version !== 1 && <p className="text-xs">Player müzik kontrol güncellemesi gerekli</p>}
    <div className="flex gap-1 flex-wrap">
      {[["previous", "Önceki"], ["play", "Çal"], ["pause", "Duraklat"], ["next", "Sonraki"]].map(([action, label]) => <Button key={action} size="sm" variant="outline" disabled={disabled} onClick={() => send(action)}>{label}</Button>)}
    </div>
    <div className="flex items-center gap-2">
      <input aria-label="Müzik ses seviyesi" type="range" min="0" max="100" disabled={disabled} value={volume ?? device.reported_volume ?? device.volume ?? 50} onChange={(e) => setVolume(Number(e.target.value))} />
      <Button size="sm" variant="outline" disabled={disabled} onClick={() => send("volume")}>Ses {volume ?? device.reported_volume ?? device.volume ?? 50}%</Button>
    </div>
    <p className="text-xs">Player sesi: {Number.isInteger(device.reported_volume) ? `${device.reported_volume}%` : "—"}</p>
    <p role="status" data-testid={`music-command-status-${device.id}`} className="text-xs">{busy ? "Komut gönderiliyor; sunucu yanıtı bekleniyor" : error ? "Komut kabulü doğrulanamadı; otomatik tekrar gönderilmedi." : trackingError || (device.status !== "online" && waiting ? "Cihaz çevrimdışı; sonuç doğrulanamadı" : command ? (expired && ["pending", "dispatched"].includes(command.status) ? "Süre doldu; sonuç doğrulanamadı" : state[command.status]) : "Komut yok")}</p>
    {trackingError && <Button size="sm" variant="outline" onClick={refresh}>Durumu yenile</Button>}
    {error && <p role="alert" className="text-xs text-rose-700">{error}</p>}
  </div>;
}
