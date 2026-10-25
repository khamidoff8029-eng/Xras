import { useEffect, useRef, useState } from "react";

// One request at a time; pause hidden tabs, abort on unmount/session change.
export function usePolling(loader, key, interval = 15000) {
  const latest = useRef(loader);
  latest.current = loader;
  const runner = useRef(() => {});
  const [state, setState] = useState({ data: null, error: null, updatedAt: null });
  useEffect(() => {
    let alive = true, running = false, queued = false, timer, controller;
    setState({ data: null, error: null, updatedAt: null });
    const run = async (force = false) => {
      if (!alive) return;
      if (document.hidden) { queued = queued || force; return; }
      if (running) { queued = queued || force; return; }
      force = force || queued;
      queued = false;
      clearTimeout(timer);
      running = true;
      controller = new AbortController();
      const deadline = setTimeout(() => controller.abort(), 20000);
      try {
        const data = await latest.current(controller.signal, force);
        if (alive) setState({ data, error: null, updatedAt: new Date().toISOString() });
      } catch {
        if (alive) setState(previous => ({ ...previous, error: "Bağlantı kurulamadı. Gösterilen bilgiler güncel olmayabilir." }));
      } finally {
        clearTimeout(deadline);
        running = false;
        if (alive) {
          if (queued) { queued = false; timer = setTimeout(() => run(true), 0); }
          else timer = setTimeout(() => run(), interval);
        }
      }
    };
    runner.current = () => run(true);
    const visible = () => run();
    document.addEventListener("visibilitychange", visible);
    run();
    return () => {
      alive = false;
      clearTimeout(timer);
      controller?.abort();
      document.removeEventListener("visibilitychange", visible);
      runner.current = () => {};
    };
  }, [key, interval]);
  return { ...state, refresh: () => runner.current() };
}
