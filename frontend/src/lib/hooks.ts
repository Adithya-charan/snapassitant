import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

/** Poll an endpoint. Pauses while the tab is hidden; keeps last good data on transient errors. */
export function usePoll<T>(path: string | null, ms = 3000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const timer = useRef<number | undefined>(undefined);
  const load = useCallback(async () => {
    if (!path) return;
    try { setData(await api<T>(path)); setError(null); }
    catch (e) { setError(e instanceof ApiError ? e.message : "Something went wrong."); }
    finally { setLoading(false); }
  }, [path]);
  useEffect(() => {
    setLoading(true); load();
    const tick = () => { if (!document.hidden) load(); timer.current = window.setTimeout(tick, ms); };
    timer.current = window.setTimeout(tick, ms);
    return () => window.clearTimeout(timer.current);
  }, [load, ms]);
  return { data, error, loading, reload: load, setData };
}
