import { useEffect, useRef, useState } from "react";
import { useAuth } from "../context/AuthContext";
import { usePolling } from "../hooks/usePolling";
import { api } from "../lib/api";
import { formatPlaybackTime, projectPlayback } from "../lib/playbackProgress";

export default function PlaybackProgress({ device, observed, fallbackDuration }) {
  const { token } = useAuth();
  const enabled = !!(device.playback_progress || observed?.playback_progress);
  const [now, setNow] = useState(() => performance.now());
  const lastFrame = useRef(null);
  useEffect(() => {
    const timer = setInterval(() => { if (!document.hidden) setNow(performance.now()); }, 1000);
    return () => clearInterval(timer);
  }, []);
  const poll = usePolling(async signal => {
    if (!enabled) return null;
    const { data } = await api.post("/operations/device-telemetry", { device_ids: [device.id] }, { signal, timeout: 4000 });
    const row = data.find(d => d.id === device.id);
    if (!row) throw new Error("Cihaz erişilemiyor");
    return { row, receivedAt: performance.now() };
  }, JSON.stringify([token, device.id, enabled]), 5000);
  let snapshot = poll.data;
  if (observed?.playback_progress && (!snapshot?.row.playback_progress || Date.parse(observed.playback_progress.received_at) > Date.parse(snapshot.row.playback_progress.received_at))) {
    snapshot = { row: observed, receivedAt: observed.progressReadAt };
  }
  const row = snapshot?.row;
  const connected = !poll.error && row?.status === "online";
  let value = projectPlayback(row?.playback_progress, row?.telemetry_server_time, snapshot?.receivedAt || 0, now,
    connected, device.current_track_id);
  const frameKey = JSON.stringify([token, device.id, row?.playback_progress?.session_id, device.current_track_id]);
  if (!value.known) lastFrame.current = null;
  else if (!connected && lastFrame.current?.key === frameKey) {
    // Freeze the last displayed frame; never jump back to an older sample on disconnect.
    value = { ...value, position: lastFrame.current.position, stale: true };
  } else lastFrame.current = { key: frameKey, position: value.position };
  return <>
    <div className="reference-timeline mt-6 h-1 rounded-full bg-slate-200 overflow-hidden" role="progressbar" aria-label="Çalma ilerlemesi (salt okunur)"
      aria-disabled="true" aria-valuemin={0} aria-valuemax={value.known ? value.duration / 1000 : undefined}
      aria-valuenow={value.known ? Math.floor(value.position / 1000) : undefined} aria-valuetext={value.known ? `${formatPlaybackTime(value.position)} / ${formatPlaybackTime(value.duration)}` : "Bilinmiyor"}>
      <div className="h-full bg-[#C5A059]" style={{ width: value.known ? `${value.position / value.duration * 100}%` : "0%" }} />
    </div>
    <div className="reference-times flex justify-between text-xs text-slate-500 mt-2 font-mono"><span data-testid="playing-elapsed">{formatPlaybackTime(value.position)}</span><span data-testid="playing-duration">{value.known ? formatPlaybackTime(value.duration) : fallbackDuration || "—:—"}</span></div>
    <p className="reference-position-note text-[11px] text-slate-400 mt-1" data-testid="progress-status">{!enabled ? "Canlı süre için Player güncellemesi gerekli." : !value.known ? "Çalma konumu bekleniyor." : value.stale ? "Bağlantı / süre bilgisi güncel değil; yeniden eşitlenmesi bekleniyor." : "Canlı çalma süresi. İleri / geri sarma kapalı."}</p>
    {row?.playback_progress?.program_status && <p data-testid="automation-status" className="text-xs text-amber-700 mt-2">{row.playback_progress.program_status}</p>}
  </>;
}
