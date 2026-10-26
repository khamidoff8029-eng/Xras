import { useRef } from "react";
import { api, getList } from "../lib/api";
import { usePolling } from "./usePolling";

// Keep the complete management list. Poll only telemetry between full refreshes.
// At most two batches in flight; session changes never reuse another tenant's data.
export function useDevicePolling(token) {
  const snapshot = useRef({ token, rows: [], loadedAt: 0 });
  return usePolling(async (signal, force) => {
    if (snapshot.current.token !== token) snapshot.current = { token, rows: [], loadedAt: 0 };
    const previous = snapshot.current;
    if (force || !previous.loadedAt || Date.now() - previous.loadedAt >= 60000) {
      const rows = (await getList("/devices", { signal })).data;
      if (signal.aborted) throw new Error("İstek iptal edildi");
      snapshot.current = { token, rows, loadedAt: Date.now() };
      return rows;
    }
    const updates = new Map();
    for (let offset = 0; offset < previous.rows.length; offset += 1000) {
      const batches = [previous.rows.slice(offset, offset + 500), previous.rows.slice(offset + 500, offset + 1000)].filter(b => b.length);
      const responses = await Promise.all(batches.map(batch => api.post("/operations/device-telemetry", {
        device_ids: batch.map(d => d.id),
      }, { signal })));
      for (const response of responses) for (const d of response.data) updates.set(d.id, d);
    }
    if (signal.aborted) throw new Error("İstek iptal edildi");
    const rows = previous.rows.filter(d => updates.has(d.id)).map(d => ({ ...d, ...updates.get(d.id) }));
    snapshot.current = { token, rows, loadedAt: previous.loadedAt };
    return rows;
  }, token, 10000);
}
