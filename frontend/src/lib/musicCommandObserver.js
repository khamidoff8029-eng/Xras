import { api } from "./api";

// Only commands submitted in this tab are watched. All controls share one
// bounded read at a time, rather than accelerating the entire fleet poll.
const observers = new Set();
let timer, controller, running = false;
const sessionToken = () => {
  try { return JSON.parse(sessionStorage.getItem("xras_auth") || "null")?.token; }
  catch { return null; }
};

function schedule(delay = 1000) {
  if (!observers.size || running || document.hidden || timer) return;
  timer = setTimeout(poll, delay);
}

function remove(observer) {
  observers.delete(observer);
  if (!observers.size) {
    clearTimeout(timer); timer = null;
    controller?.abort();
    document.removeEventListener("visibilitychange", visibility);
  }
}

function visibility() {
  if (document.hidden) {
    clearTimeout(timer); timer = null;
    controller?.abort();
  } else schedule(0);
}

async function poll() {
  timer = null;
  for (const observer of observers) {
    if (observer.token !== sessionToken()) { remove(observer); continue; }
    if (Date.now() >= observer.deadline) {
      observer.onError("Süre doldu; Player sonucu doğrulanamadı.");
      remove(observer);
    }
  }
  if (!observers.size || document.hidden) return;
  const ids = [...new Set([...observers].map(o => o.deviceId))].slice(0, 500);
  const batch = [...observers].filter(o => ids.includes(o.deviceId));
  running = true;
  controller = new AbortController();
  let delay = 1000;
  try {
    const { data } = await api.post("/operations/device-telemetry", { device_ids: ids },
      { signal: controller.signal, timeout: 4000 });
    if (!Array.isArray(data)) throw new Error("Invalid telemetry");
    for (const observer of batch) {
      if (!observers.has(observer) || observer.token !== sessionToken() || document.hidden) continue;
      if (Date.now() >= observer.deadline) {
        observer.onError("Süre doldu; Player sonucu doğrulanamadı.");
        remove(observer); continue;
      }
      const row = data.find(d => d.id === observer.deviceId);
      if (!row || row.status !== "online" || !row.activated) {
        observer.onError("Cihaz çevrimdışı veya erişilemiyor; sonuç doğrulanamadı.", row);
        remove(observer); continue;
      }
      const command = row.music_command;
      if (!command || command.id !== observer.commandId) {
        observer.onError("Komut değişti; bu komutun sonucu doğrulanamadı.", row);
        remove(observer); continue;
      }
      if (!["pending", "dispatched", "applied", "failed"].includes(command.status)) {
        observer.onError("Komut yanıtı geçersiz; sonuç doğrulanamadı.");
        remove(observer); continue;
      }
      observer.failures = 0;
      observer.onUpdate(row);
      if (["applied", "failed"].includes(command.status)) remove(observer);
      else {
        // Rotate outstanding devices for fairness if more than 500 are watched.
        observers.delete(observer); observers.add(observer);
      }
    }
  } catch (error) {
    if (!controller.signal.aborted) {
      delay = 3000;
      for (const observer of batch) {
        if (!observers.has(observer) || observer.token !== sessionToken()) continue;
        observer.failures += 1;
        const denied = [401, 403, 404].includes(error.response?.status);
        if (denied || observer.failures >= 3) {
          observer.onError("Komut sonucu alınamadı; uygulanmış olduğu doğrulanamadı.");
          remove(observer);
        }
      }
    }
  } finally {
    running = false;
    controller = null;
    schedule(delay);
  }
}

export function watchMusicCommand({ deviceId, command, token, onUpdate, onError }) {
  const seconds = Number.isInteger(command.timeout_seconds) ? Math.max(1, Math.min(900, command.timeout_seconds)) : 60;
  const observer = { deviceId, commandId: command.id, token, onUpdate, onError,
    failures: 0, deadline: Math.min(Date.parse(command.expires_at), Date.now() + seconds * 1000) };
  if (!Number.isFinite(observer.deadline)) throw new Error("Geçersiz komut süresi");
  if (!observers.size) document.addEventListener("visibilitychange", visibility);
  observers.add(observer);
  schedule();
  return () => remove(observer);
}
