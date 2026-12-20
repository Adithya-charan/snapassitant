import { emit } from "@/lib/monitor";

const SLOW_MS = 30000;
/** Wraps an AI call: reports "timeout" if it is still pending after 30s, then ok/error when it settles (state only, no content). */
export async function trackAi<T>(feature: string, call: () => Promise<T>): Promise<T> {
  const t0 = Date.now();
  let slow = false;
  const timer = window.setTimeout(() => { slow = true; emit("ai_feature", { feature, state: "timeout", wait_ms: Date.now() - t0 }, "warning"); }, SLOW_MS);
  try {
    const r = await call();
    emit("ai_feature", { feature, state: "ok", wait_ms: Date.now() - t0 });
    return r;
  } catch (e) {
    emit("ai_feature", { feature, state: slow ? "timeout" : "error", wait_ms: Date.now() - t0 }, "error");
    throw e;
  } finally { window.clearTimeout(timer); }
}
