export interface User { id: string; email: string; name: string; role: "student" | "agent" | "admin"; language_pref: string; model_pref?: string | null; diagnostics_consent?: boolean }
export interface TokenOut { access_token: string; user: User; diagnostic?: boolean }

export class ApiError extends Error {
  constructor(public status: number, message: string, public code?: string) { super(message); }
}

let accessToken: string | null = null;
export const setToken = (t: string | null) => { accessToken = t; };
export const getToken = () => accessToken;

/** Observer for the monitor: every API call reports its outcome (method, normalised path, status, timing, trace id). */
export interface RequestInfo { method: string; path: string; status: number; duration_ms: number; network_error?: boolean; timeout?: boolean; code?: string; trace_id: string }
let observer: ((r: RequestInfo) => void) | null = null;
export const observeRequests = (fn: ((r: RequestInfo) => void) | null) => { observer = fn; };

const hex = (n: number) => Array.from(crypto.getRandomValues(new Uint8Array(n)), b => b.toString(16).padStart(2, "0")).join("");

/** Group ids so one endpoint = one key (course codes, lesson ids, uuids, attempt ids). */
export function normalisePath(p: string): string {
  return p.split("?")[0].split("/").map(seg =>
    /^[0-9a-f]{8}-[0-9a-f]{4}-/i.test(seg) || /^[A-Z][A-Z0-9]*(-[A-Z0-9]+)*-\d+/.test(seg) || /^\d+$/.test(seg) ? ":id" : seg).join("/")
    .replace(/(\/tests\/)[^/]+/, "$1:code");
}

interface Opts { timeoutMs?: number; quiet?: boolean }

async function request(path: string, init: RequestInit, opts: Opts): Promise<Response> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const traceId = hex(16);
  headers.set("traceparent", `00-${traceId}-${hex(8)}-01`);       // W3C trace context: ties this request to the backend's spans
  const ctl = new AbortController();
  let timedOut = false;
  const timer = window.setTimeout(() => { timedOut = true; ctl.abort(); }, opts.timeoutMs ?? 30000);
  const t0 = performance.now();
  const report = (r: Partial<RequestInfo>) => {
    if (opts.quiet || !observer) return;
    observer({ method: (init.method ?? "GET").toUpperCase(), path: normalisePath(path), status: 0, duration_ms: Math.round(performance.now() - t0), trace_id: traceId, ...r });
  };
  try {
    const res = await fetch(`/api/v1${path}`, { ...init, headers, credentials: "include", signal: ctl.signal });
    let code: string | undefined;
    if (!res.ok && observer && !opts.quiet) { try { code = problem(await res.clone().json(), "").code; } catch { /* body is not JSON */ } }
    report({ status: res.status, code });
    return res;
  } catch {
    report({ status: 0, network_error: !timedOut, timeout: timedOut });
    throw new ApiError(0, timedOut ? "That took too long. Please try again." : "Can't reach the server. Check your connection and try again.", timedOut ? "TIMEOUT" : "NETWORK");
  } finally { window.clearTimeout(timer); }
}

function problem(data: unknown, fallback: string): { message: string; code?: string } {
  const d = (data as { detail?: unknown }).detail;
  if (typeof d === "string") return { message: d };
  if (d && typeof d === "object") {
    const o = d as { message?: unknown; code?: unknown };
    return { message: typeof o.message === "string" ? o.message : fallback, code: typeof o.code === "string" ? o.code : undefined };
  }
  return { message: fallback };
}

export async function api<T>(path: string, init: RequestInit = {}, opts: Opts = {}): Promise<T> {
  const res = await request(path, init, opts);
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const p = problem(data, "Something went wrong. Please try again.");
    throw new ApiError(res.status, p.message, p.code);
  }
  return data as T;
}

/** Fetch binary audio (e.g. /voice/speak). */
export async function apiBlob(path: string, init: RequestInit = {}): Promise<Blob> {
  const res = await request(path, init, {});
  if (!res.ok) {
    const p = problem(await res.json().catch(() => ({})), "Voice is unavailable right now.");
    throw new ApiError(res.status, p.message, p.code);
  }
  return res.blob();
}
