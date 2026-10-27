export function formatPlaybackTime(milliseconds) {
  if (!Number.isFinite(milliseconds) || milliseconds < 0) return "—:—";
  const seconds = Math.floor(milliseconds / 1000);
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60].map(n => String(n).padStart(2, "0")).join(":");
}

export function projectPlayback(sample, serverTime, receivedAt, now, connected, trackId) {
  const unknown = { known: false, position: null, duration: null, stale: true };
  if (!sample || sample.track_id !== trackId || !Number.isInteger(sample.position_ms) || !Number.isInteger(sample.duration_ms)
    || sample.position_ms < 0 || sample.duration_ms <= 0 || sample.position_ms > sample.duration_ms) return unknown;
  const ageAtRead = Date.parse(serverTime) - Date.parse(sample.received_at);
  if (!Number.isFinite(ageAtRead) || ageAtRead < -1000) return unknown;
  const age = Math.max(0, ageAtRead) + Math.max(0, now - receivedAt);
  const advancing = connected && sample.state === "playing";
  return { known: true, duration: sample.duration_ms,
    position: Math.min(sample.duration_ms, sample.position_ms + (advancing ? Math.min(age, 7000) : 0)),
    stale: !connected || age > 7000, state: sample.state };
}
