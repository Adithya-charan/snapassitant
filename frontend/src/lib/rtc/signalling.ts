import { api, getToken, setToken, type TokenOut } from "../api";

export type SigState = "connecting" | "open" | "reconnecting" | "closed";
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type SigMsg = { type: string } & Record<string, any>;

export const uid = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), b => b.toString(16).padStart(2, "0")).join("");

/** Authenticated WebSocket to /api/v1/rtc/ws. The token is sent as the first message (never in the URL).
 *  Reconnects with backoff; the server answers every (re)connect with `session.ready` carrying the live call, so state is always recoverable. */
export class Signalling {
  private ws: WebSocket | null = null;
  private tries = 0;
  private stopped = false;
  private timer = 0;
  private ping = 0;
  state: SigState = "connecting";
  constructor(private onMessage: (m: SigMsg) => void, private onState: (s: SigState) => void) {}

  start() {
    this.stopped = false;
    window.addEventListener("online", this.kick);
    this.open();
  }
  stop() {
    this.stopped = true;
    window.removeEventListener("online", this.kick);
    window.clearTimeout(this.timer); window.clearInterval(this.ping);
    this.ws?.close(); this.ws = null;
    this.set("closed");
  }
  private kick = () => { if (!this.stopped && this.state !== "open") { window.clearTimeout(this.timer); this.open(); } };
  private set(s: SigState) { this.state = s; this.onState(s); }

  private open() {
    const token = getToken();
    if (!token) { this.retry(); return; }
    this.set(this.tries ? "reconnecting" : "connecting");
    const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/v1/rtc/ws`);
    this.ws = ws;
    ws.onopen = () => ws.send(JSON.stringify({ type: "auth", token }));
    ws.onmessage = ev => {
      let m: SigMsg; try { m = JSON.parse(ev.data); } catch { return; }
      if (m.type === "session.ready") { this.tries = 0; this.set("open"); window.clearInterval(this.ping); this.ping = window.setInterval(() => this.send({ type: "ping" }), 25000); }
      this.onMessage(m);
    };
    ws.onclose = async ev => {
      window.clearInterval(this.ping);
      if (this.ws !== ws) return;
      this.ws = null;
      if (this.stopped) return;
      if (ev.code === 4401) {                                       // token expired: get a fresh one, then reconnect
        try { const t = await api<TokenOut>("/auth/refresh", { method: "POST" }, { quiet: true }); setToken(t.access_token); } catch { /* retry below */ }
      }
      this.retry();
    };
    ws.onerror = () => { /* onclose follows */ };
  }
  private retry() {
    if (this.stopped) return;
    this.set("reconnecting");
    this.tries += 1;
    this.timer = window.setTimeout(() => this.open(), Math.min(8000, 400 * 2 ** Math.min(this.tries, 5)));
  }
  send(m: SigMsg): boolean {
    if (this.ws?.readyState !== WebSocket.OPEN) return false;
    this.ws.send(JSON.stringify(m)); return true;
  }
}
