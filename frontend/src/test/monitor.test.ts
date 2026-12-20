import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, normalisePath, observeRequests, setToken } from "../lib/api";
import { active, emit, flush, pageFacts, setMonitorUser, setPageFacts } from "../lib/monitor";

const sent = () => (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls
  .filter(c => String(c[0]).endsWith("/telemetry/events")).map(c => JSON.parse(String((c[1] as RequestInit).body)));

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ accepted: 1 }), { status: 202, headers: { "Content-Type": "application/json" } })));
  setToken(null);
});
afterEach(() => { setMonitorUser("guest", false); observeRequests(null); vi.unstubAllGlobals(); });

describe("monitoring is consent-gated", () => {
  it("sends nothing until the student has agreed", async () => {
    setMonitorUser("student", false);
    emit("js_error", { message: "boom" });
    await flush();
    expect(sent()).toHaveLength(0);
    expect(active()).toBe(false);
  });

  it("never monitors staff or the Browser Agent's own read-only session, even with consent flagged", async () => {
    for (const [role, diagnostic] of [["agent", false], ["admin", false], ["student", true]] as const) {
      setMonitorUser(role, true, diagnostic);
      emit("js_error", { message: "boom" });
      await flush();
    }
    expect(sent()).toHaveLength(0);
  });

  it("sends events once the student has agreed, and drops the queue again when consent is withdrawn", async () => {
    setMonitorUser("student", true);
    emit("mic_error", { name: "NotAllowedError" }, "warning");
    await flush();
    expect(sent()).toHaveLength(1);
    expect(sent()[0].events[0]).toMatchObject({ kind: "mic_error", payload: { name: "NotAllowedError" } });
    emit("js_error", { message: "queued then withdrawn" });
    setMonitorUser("student", false);
    await flush();
    expect(sent()).toHaveLength(1);
  });
});

describe("api client", () => {
  it("groups ids so one endpoint is one key", () => {
    expect(normalisePath("/platform/lessons/FULLSTACK-101-L2/playback?x=1")).toBe("/platform/lessons/:id/playback");
    expect(normalisePath("/incidents/b19fc097-7c92-4497-b995-cce7ca9bccbc/approve")).toBe("/incidents/:id/approve");
    expect(normalisePath("/tests/DSA-QUIZ-1/attempts")).toBe("/tests/:code/attempts");
  });

  it("turns a structured error into ApiError with the machine-readable code", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: { code: "ACCESS_NOT_GRANTED", message: "Access is not active yet." } }), { status: 403 })));
    const seen: Array<{ status: number; code?: string; path: string; trace_id: string }> = [];
    observeRequests(r => seen.push(r));
    await expect(api("/platform/lessons/FULLSTACK-101-L2/playback")).rejects.toMatchObject({ status: 403, code: "ACCESS_NOT_GRANTED", message: "Access is not active yet." });
    expect(seen[0]).toMatchObject({ status: 403, code: "ACCESS_NOT_GRANTED", path: "/platform/lessons/:id/playback" });
    expect(seen[0].trace_id).toMatch(/^[0-9a-f]{32}$/);
  });

  it("sends a W3C traceparent header and never reports its own telemetry calls when quiet", async () => {
    const seen: unknown[] = [];
    observeRequests(r => seen.push(r));
    await api("/telemetry/events", { method: "POST", body: "{}" }, { quiet: true });
    const headers = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls[0][1].headers as Headers;
    expect(headers.get("traceparent")).toMatch(/^00-[0-9a-f]{32}-[0-9a-f]{16}-01$/);
    expect(seen).toHaveLength(0);
  });

  it("reports a network failure honestly instead of a blank error", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    const seen: Array<{ status: number; network_error?: boolean }> = [];
    observeRequests(r => seen.push(r));
    const err = (await api("/platform/courses").catch(e => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.code).toBe("NETWORK");
    expect(seen[0]).toMatchObject({ status: 0, network_error: true });
  });
});

describe("page facts for the assistant", () => {
  afterEach(() => setPageFacts(null));
  it("reads the live state only when asked, and nothing when no page registered one", () => {
    expect(pageFacts()).toBeUndefined();
    let state = "paused";
    const provider = vi.fn(() => ({ lesson: "X-L1", playback_state: state }));
    setPageFacts(provider);
    expect(provider).not.toHaveBeenCalled();                  // not polled in the background
    expect(pageFacts()).toEqual({ lesson: "X-L1", playback_state: "paused" });
    state = "playing";
    expect(pageFacts()?.playback_state).toBe("playing");      // always the current state, never a stale copy
    expect(provider).toHaveBeenCalledTimes(2);
  });
  it("a failing provider can never break sending a message", () => {
    setPageFacts(() => { throw new Error("video element gone"); });
    expect(pageFacts()).toBeUndefined();
  });
  it("is cleared when the page unregisters", () => {
    setPageFacts(() => ({ a: 1 })); setPageFacts(null);
    expect(pageFacts()).toBeUndefined();
  });
});
