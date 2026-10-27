import { useEffect, useRef, useState } from "react";
import { Music2, Play, Pause, SkipBack, SkipForward, Wifi, WifiOff } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { watchMusicCommand } from "../lib/musicCommandObserver";
import { api, getList } from "../lib/api";
import PlaybackProgress from "./PlaybackProgress";
import TransitionStatus from './TransitionStatus';
import { errMsg } from "./FormDialog";

export default function NowPlaying({ devices, stale, refresh, selectedDeviceId, onSelectDevice }) {
  const [selected, setSelected] = useState("");
  const device = devices.find(d => d.id === (selectedDeviceId ?? selected)) || devices[0];
  return <section className="bg-white rounded-xl p-4 text-slate-900 border border-slate-200" data-testid="now-playing">
    <h2 className="font-display font-semibold text-base mb-2">Şu Anda Çalan</h2>
    <label className="sr-only" htmlFor="playing-device">Kontrol edilecek cihaz</label>
    <select id="playing-device" data-testid="playing-device" className="w-full rounded-lg border border-slate-200 bg-white text-xs p-2 mb-3" value={device?.id || ""} onChange={e => { setSelected(e.target.value); onSelectDevice?.(e.target.value); }} disabled={!devices.length}>
      {!devices.length && <option value="">Cihaz bulunamadı</option>}
      {devices.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
    </select>
    {device ? <DevicePlayer key={device.id} device={device} stale={stale} refresh={refresh} /> : <p className="text-sm text-slate-500">Bu hesap için görüntülenebilen cihaz yok.</p>}
  </section>;
}

function DevicePlayer({ device, stale, refresh }) {
  const [track, setTrack] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [submitted, setSubmitted] = useState(null);
  const lock = useRef(false);
  const { token } = useAuth();
  const lifecycle = useRef(null);
  const [trackingError, setTrackingError] = useState("");
  const [acknowledgement, setAcknowledgement] = useState(null);
  const [progressRow, setProgressRow] = useState(null);
  useEffect(() => {
    const session = { active: true, cancel: null, controller: null };
    lifecycle.current = session;
    lock.current = false; setBusy(false); setSubmitted(null); setError(""); setTrackingError(""); setAcknowledgement(null); setProgressRow(null);
    return () => { session.active = false; session.cancel?.(); session.controller?.abort(); };
  }, [token, device.id]);
  useEffect(() => {
    setTrack(null);
    if (!device.current_track_id || !device.customer_id) return;
    const controller = new AbortController();
    getList("/tracks", { params: { customer_id: device.customer_id }, signal: controller.signal }).then(response => {
      if (!controller.signal.aborted) setTrack(response.data.find(t => t.id === device.current_track_id && t.customer_id === device.customer_id) || null);
    }).catch(() => {}); // Catalog failure must never prevent device-state display.
    return () => controller.abort();
  }, [device.current_track_id, device.customer_id]);
  const remote = device.music_command;
  const newer = remote && submitted && remote.id !== submitted.id
    && Date.parse(remote.expires_at) > Date.parse(submitted.expires_at);
  const command = newer ? remote : remote?.id === submitted?.id && ["applied", "failed"].includes(remote?.status)
    ? remote : submitted || remote;
  const expired = command && Date.parse(command.expires_at) <= Date.now();
  const pending = command && ["pending", "dispatched"].includes(command.status);
  const interruptible = (progressRow || device).playback_progress?.transition_protocol === 1 && ['next','previous'].includes(command?.action);
  const disabled = busy || (pending && !expired && !interruptible) || stale || device.status !== "online" || !device.activated || device.music_control_version !== 1;
  // An applied command is Player acknowledgement, not evidence of audible output.
  const acknowledged = command?.status === "applied" && !trackingError && device.status === "online";
  const awaitingHeartbeat = acknowledgement && acknowledgement.id === command?.id
    && Date.parse(device.last_seen) <= Date.parse(acknowledgement.lastSeen);
  const playing = acknowledged && awaitingHeartbeat && ["play", "pause"].includes(command.action)
    ? command.action === "play" : device.playback_state === "playing";
  const knownState = ["playing", "paused", "stopped", "idle"].includes(device.playback_state);
  const send = async action => {
    if (disabled || lock.current) return;
    const session = lifecycle.current;
    session.controller = new AbortController();
    lock.current = true; setBusy(true); setError(""); setTrackingError(""); setAcknowledgement(null);
    try {
      const { data } = await api.post(`/devices/${encodeURIComponent(device.id)}/music`, { action },
        { signal: session.controller.signal, timeout: 10000 });
      if (!session.active) return;
      if (!data?.id || data.action !== action || data.status !== "pending" || !Number.isFinite(Date.parse(data.expires_at)))
        throw new Error("Komut kabul yanıtı doğrulanamadı; otomatik tekrar gönderilmedi.");
      setSubmitted(data);
      session.cancel?.();
      session.cancel = watchMusicCommand({ deviceId: device.id, command: data, token,
        onUpdate: row => {
          if (!session.active) return;
          setTrackingError("");
          setProgressRow({ ...row, progressReadAt: performance.now() });
          setSubmitted(previous => previous?.id === data.id ? row.music_command : previous);
          if (row.music_command.status === "applied") setAcknowledgement({ id: data.id, lastSeen: row.last_seen });
        },
        onError: message => { if (session.active) setTrackingError(message); },
      });
    } catch (e) { if (session.active) setError(errMsg(e)); }
    finally { if (session.active) { lock.current = false; setBusy(false); } }
  };
  const status = { playing: "Çalıyor", paused: "Duraklatıldı", stopped: "Durduruldu", idle: "Bekliyor", retrying: "Tekrar deneniyor", error: "Çalma hatası" }[device.playback_state] || "Çalma durumu bildirilmedi";
  return <div className="reference-player" data-testid="device-player">
    <div className="reference-artwork aspect-square w-full max-w-[240px] mx-auto rounded-xl bg-gradient-to-br from-[#262219] to-[#0c0c0c] border border-[#C5A059]/40 flex flex-col items-center justify-center gap-3 text-[#C5A059]" role="img" aria-label="Albüm kapağı mevcut değil">
      <Music2 size={36} strokeWidth={1} /><span className="text-xs tracking-[0.25em]">XRAS</span>
    </div>
    <p className="sr-only">Albüm görseli sağlanmıyor</p>
    <h3 data-testid="playing-title" className="font-display text-xl font-semibold mt-5 break-words">{device.current_track_title || "Parça bilgisi yok"}</h3>
    <p data-testid="playing-artist" className="text-sm text-slate-500 mt-1">{device.current_track_artist || "Sanatçı bildirilmedi"}</p>
    <p className="reference-player-playlist text-xs text-[#8b6f2f] mt-2">{device.active_playlist_name || "Çalma listesi bildirilmedi"}</p>
    <PlaybackProgress device={device} stale={stale} observed={progressRow} fallbackDuration={track?.duration && track.duration !== "0:00" ? track.duration : null} />
    <TransitionStatus device={progressRow || device} stale={stale} />
    <div className="reference-player-controls flex items-center justify-center gap-6 my-2">
      <button aria-label="Önceki parça" data-testid="playing-previous" disabled={disabled} onClick={() => send("previous")} className="p-3 rounded-full hover:bg-slate-100 disabled:opacity-30 disabled:cursor-not-allowed"><SkipBack size={23} /></button>
      <button aria-label={playing ? "Duraklat" : "Çal"} data-testid="playing-toggle" disabled={disabled || !knownState} onClick={() => send(playing ? "pause" : "play")} className="w-12 h-12 rounded-full bg-white border-2 border-[#EAC65A] hover:bg-[#C5A059]/10 flex items-center justify-center text-black disabled:opacity-30 disabled:cursor-not-allowed">{playing ? <Pause size={28} fill="currentColor" /> : <Play size={28} fill="currentColor" />}</button>
      <button aria-label="Sonraki parça" data-testid="playing-next" disabled={disabled} onClick={() => send("next")} className="p-3 rounded-full hover:bg-slate-100 disabled:opacity-30 disabled:cursor-not-allowed"><SkipForward size={23} /></button>
    </div>
    <div className="flex items-center justify-center gap-2 text-xs text-slate-500">{device.status === "online" ? <Wifi size={14} className="text-emerald-600" /> : <WifiOff size={14} className="text-rose-600" />}<span data-testid="playing-state">{device.status === "online" ? "Çevrimiçi" : "Çevrimdışı"} · {status}</span></div>
    {device.audio_source && device.audio_source !== "music" && <p className="text-xs text-amber-700 mt-2">Anons sırasında müzik bekleyebilir.</p>}
    {device.music_control_version !== 1 && <p className="text-xs text-amber-700 mt-2">Player müzik kontrol güncellemesi gerekli</p>}
    {stale && <p role="alert" className="text-xs text-rose-700 mt-2">Cihaz verisi güncellenemedi; kontrol kapalı.</p>}
    <p role="status" data-testid="playing-command" className="text-xs text-slate-500 mt-3">{busy ? "Komut gönderiliyor; sunucu yanıtı bekleniyor" : error ? "Komut kabulü doğrulanamadı" : trackingError || (command ? (pending && expired ? "Süre doldu; sonuç doğrulanamadı" : ({pending:"Komut bekliyor",dispatched:"Player onayı bekleniyor",applied:"Uygulandı",failed:"Uygulanamadı"})[command.status]) : "")}</p>
    {acknowledged && <p className="text-xs text-slate-500">Player komutu onayladı; ses durumu son telemetriden gösterilir.</p>}
    {error && <p role="alert" className="text-xs text-rose-700 mt-2">{error}</p>}
  </div>;
}
