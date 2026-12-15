import { useEffect, useRef, useState } from "react";

export function usePolling(fn, { enabled = true, intervalMs = 2000, maxBackoffMs = 30000 } = {}) {
  const [retrying, setRetrying] = useState(false);
  const fnRef = useRef(fn);
  fnRef.current = fn;

  useEffect(() => {
    if (!enabled) {
      setRetrying(false);
      return undefined;
    }

    let cancelled = false;
    let timerId = null;
    let currentDelay = intervalMs;
    let controller = null;

    async function tick() {
      if (cancelled) return;
      if (typeof document !== "undefined" && document.hidden) {
        timerId = setTimeout(tick, intervalMs);
        return;
      }
      controller = new AbortController();
      try {
        await fnRef.current(controller.signal);
        if (!cancelled) {
          currentDelay = intervalMs;
          setRetrying(false);
        }
      } catch (err) {
        if (!cancelled && err?.name !== "AbortError") {
          setRetrying(true);
          currentDelay = Math.min(currentDelay * 2, maxBackoffMs);
        }
      }
      if (!cancelled) {
        timerId = setTimeout(tick, currentDelay);
      }
    }

    timerId = setTimeout(tick, intervalMs);

    function onVisibility() {
      if (!document.hidden && !cancelled) {
        clearTimeout(timerId);
        currentDelay = intervalMs;
        tick();
      }
    }
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", onVisibility);
    }

    return () => {
      cancelled = true;
      clearTimeout(timerId);
      if (controller) controller.abort();
      if (typeof document !== "undefined") {
        document.removeEventListener("visibilitychange", onVisibility);
      }
    };
  }, [enabled, intervalMs, maxBackoffMs]);

  return { retrying };
}
