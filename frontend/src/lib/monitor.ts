/**
 * Passive monitoring of the student's own session (consent-gated).
 * Sends only a fixed vocabulary of events with no page content, no form values, no keystrokes, no cookies/tokens
 * (the server drops unknown fields and masks emails/phones/tokens again). Nothing is sent until the student agrees.
 */
import { api, observeRequests, type RequestInfo } from "./api";

export interface Ev { kind: string; payload?: Record<string, unknown>; severity?: "info" | "warning" | "error"; page?: string; activity?: string; trace_id?: string }

const SESSION = crypto.randomUUID();
const state = { consent: false, role: "guest" as string, diagnostic: false, page: "/", feature: "other", label: "", queue: [] as Ev[], timer: 0 as number | undefined,
  facts: null as null | (() => Record<string, unknown>) };
const listeners = new Set<() => void>();

export function setMonitorUser(role: string, consent: boolean, diagnostic = false) {
  state.role = role; state.consent = consent; state.diagnostic = diagnostic;
  if (!active()) state.queue = [];
  listeners.forEach(l => l());
}
export const active = () => state.consent && state.role === "student" && !state.diagnostic;   // never monitor staff or the Browser Agent itself
export const subscribe = (fn: () => void) => { listeners.add(fn); return () => { listeners.delete(fn); }; };

export function setPage(path: string, feature: string, label = "") { state.page = path; state.feature = feature; state.label = label; }
export const currentPage = () => ({ path: state.page, feature: state.feature, label: state.label });

/** A page can register a function that reports what it is doing right now (e.g. the lesson player's video state). It is called only
 *  when the student sends the assistant a message, so the assistant sees the live state, not a stale copy. State only: never content,
 *  tokens, or form values (the server whitelists and masks again). */
export function setPageFacts(fn: (() => Record<string, unknown>) | null) { state.facts = fn; }
export function pageFacts(): Record<string, unknown> | undefined {
  try { return state.facts?.() ?? undefined; } catch { return undefined; }
}

const mask = (s: unknown, n = 200) => String(s ?? "").replace(/[\w.+-]+@[\w-]+\.[\w.-]+/g, "[email]").replace(/eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{4,}/g, "[token]").slice(0, n);

export function emit(kind: string, payload: Record<string, unknown> = {}, severity: Ev["severity"] = "info", extra: Partial<Ev> = {}) {
  if (!active()) return;
  state.queue.push({ kind, payload, severity, page: state.page, activity: state.feature, ...extra });
  if (state.queue.length >= 10) void flush();
  else if (!state.timer) state.timer = window.setTimeout(() => { state.timer = undefined; void flush(); }, 3000);
}

export async function flush(): Promise<void> {
  if (!active() || !state.queue.length) return;
  const events = state.queue.splice(0, 50);
  try { await api("/telemetry/events", { method: "POST", body: JSON.stringify({ session_id: SESSION, events }) }, { quiet: true, timeoutMs: 8000 }); }
  catch { /* telemetry must never disturb the student; events are dropped, not retried forever */ }
}

let started = false;
export function startMonitor() {
  if (started) return; started = true;
  window.addEventListener("error", e => {
    if (!e.message || e.message.startsWith("ResizeObserver")) return;
    emit("js_error", { message: mask(e.message), source: (e.filename || "").split("/").pop() || "", line: e.lineno }, "error");
  });
  window.addEventListener("unhandledrejection", e => emit("unhandled_rejection", { message: mask((e.reason as Error)?.message ?? e.reason) }, "error"));
  const orig = console.error;
  console.error = (...a: unknown[]) => { orig(...a); try { emit("console_error", { message: mask(a.map(x => (x instanceof Error ? x.message : typeof x === "string" ? x : "")).join(" ")) }, "warning"); } catch { /* ignore */ } };
  observeRequests((r: RequestInfo) => {
    if (r.path.startsWith("/telemetry")) return;
    emit("api_request", { method: r.method, path: r.path, status: r.status, duration_ms: r.duration_ms, network_error: r.network_error, timeout: r.timeout, code: r.code },
      r.status >= 500 || r.status === 0 ? "error" : r.status >= 400 ? "warning" : "info", { trace_id: r.trace_id });
  });
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") void flush(); });
}
