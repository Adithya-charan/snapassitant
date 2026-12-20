import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "./api";

/** Load-once data hook with explicit loading / error / reload (no silent failures). */
export function useApi<T>(path: string | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(!!path);
  const load = useCallback(async () => {
    if (!path) return;
    setLoading(true);
    try { setData(await api<T>(path)); setError(null); }
    catch (e) { setError(e instanceof ApiError ? e : new ApiError(0, "Something went wrong.")); }
    finally { setLoading(false); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  useEffect(() => { void load(); }, [load]);
  // between "path became available" and the effect that starts loading there is one render with no data yet: that is still loading
  return { data, error, loading: loading || (!!path && data === null && error === null), reload: load, setData };
}
