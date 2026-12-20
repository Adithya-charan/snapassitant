/** Human voice calls over WebRTC. Audio flows browser-to-browser (via STUN/TURN); the backend only authorises and relays signalling.
 *  Nothing here claims "connected" unless the server has recorded that BOTH peer connections reached `connected`. */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiError } from "../api";
import { useAuth } from "../auth";
import { Signalling, uid, type SigMsg, type SigState } from "./signalling";

export interface CallView {
  id: string; state: string; escalation_id: string; conversation_id: string | null; ticket_id: string | null; initiated_by: "student" | "admin";
  student: { id: string; name: string } | null; admin: { id: string; name: string } | null;
  created_at: string; accepted_at: string | null; connected_at: string | null; ended_at: string | null;
  duration_s: number | null; failure_reason: string | null; end_reason: string | null;
}
type Role = "student" | "admin";
export interface MicIssue { reason: "mic_denied" | "mic_unavailable" | "insecure"; message: string }
export interface MediaStats { rxBytes: number; txBytes: number; rttMs: number | null; route: "relay" | "direct" | null; pc: string }
export const LIVE = ["requested", "waiting_for_admin", "ringing", "accepted", "connecting", "connected"];
export const TERMINAL = ["ended", "rejected", "failed", "cancelled"];
const SIGNALLING = ["accepted", "connecting", "connected"];
const RANK: Record<string, number> = { requested: 0, waiting_for_admin: 1, ringing: 2, accepted: 3, connecting: 4, connected: 5 };

export const FAIL_TEXT: Record<string, string> = {
  no_admin_available: "No support agent was available.", ring_timeout: "Nobody answered in time.", connect_timeout: "Audio could not be connected.",
  ice_failed: "The network connection could not be established (a firewall may be blocking audio).", peer_disconnected: "The other person went offline.",
  mic_unavailable: "A microphone could not be used.", mic_denied: "Microphone permission was denied.", client_error: "A technical error occurred.", declined: "The call was declined.",
};

interface Voice {
  call: CallView | null; you: Role | null; sig: SigState; label: string; muted: boolean; seconds: number; busy: boolean;
  micIssue: MicIssue | null; audioBlocked: boolean; error: string | null; stats: MediaStats | null;
  requestCall: (escalationId: string) => Promise<void>; accept: () => Promise<void>; reject: () => Promise<void>; cancel: () => Promise<void>; end: () => Promise<void>;
  toggleMute: () => void; dismiss: () => void; retryMic: () => Promise<void>; resumeAudio: () => void;
}
const Ctx = createContext<Voice | null>(null);
export const useVoice = () => { const c = useContext(Ctx); if (!c) throw new Error("useVoice outside VoiceProvider"); return c; };

/** Subscribe to events pushed over the signalling socket (chat messages for the open conversation, staff queue changes). */
export const onChat = (fn: (conversationId: string, message: import("../types").Message) => void) => {
  const h = (e: Event) => { const d = (e as CustomEvent).detail; fn(d.conversation_id, d.message); };
  window.addEventListener("resolveiq:chat", h); return () => window.removeEventListener("resolveiq:chat", h);
};
export const onQueueChanged = (fn: () => void) => { window.addEventListener("resolveiq:queue", fn); return () => window.removeEventListener("resolveiq:queue", fn); };

/** `localStorage.rtcdebug = "1"` prints a timeline of the negotiation (no SDP, no credentials) to the console. */
const dbg = (...a: unknown[]) => { try { if (localStorage.getItem("rtcdebug")) console.log("[rtc]", Math.round(performance.now()), ...a); } catch { /* storage blocked */ } };

/** STUN/TURN settings are fetched when a call starts ringing and reused for a few minutes (the TURN credentials stay valid for 10). */
type IceCfg = { iceServers: RTCIceServer[]; relay_only: boolean };
let iceCache: { at: number; cfg: Promise<IceCfg> } | null = null;
const iceConfig = (): Promise<IceCfg> => {
  if (iceCache && Date.now() - iceCache.at < 4 * 60_000) return iceCache.cfg;
  const cfg = api<IceCfg>("/rtc/config", {}, { quiet: true });
  iceCache = { at: Date.now(), cfg }; cfg.catch(() => { iceCache = null; });
  return cfg;
};

function micError(e: unknown): MicIssue {
  const n = (e as { name?: string })?.name;
  if (n === "NotAllowedError" || n === "SecurityError") return { reason: "mic_denied", message: "Microphone access is blocked. Click the lock/camera icon in your browser's address bar, allow the microphone for this site, then press Retry." };
  if (n === "NotFoundError" || n === "OverconstrainedError") return { reason: "mic_unavailable", message: "No microphone was found. Plug one in or choose one in your system settings, then press Retry." };
  if (n === "NotReadableError" || n === "AbortError") return { reason: "mic_unavailable", message: "Your microphone is being used by another app. Close it, then press Retry." };
  return { reason: "mic_unavailable", message: "The microphone could not be started. Press Retry, or check your browser settings." };
}

export function VoiceProvider({ children }: { children: ReactNode }) {
  const { user, diagnostic } = useAuth();
  const enabled = !!user && !diagnostic;
  const [call, setCallState] = useState<CallView | null>(null);
  const [you, setYou] = useState<Role | null>(null);
  const [sig, setSig] = useState<SigState>("closed");
  const [muted, setMuted] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [busy, setBusy] = useState(false);
  const [micIssue, setMicIssue] = useState<MicIssue | null>(null);
  const [audioBlocked, setAudioBlocked] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pcState, setPcState] = useState("new");
  const [stats, setStats] = useState<MediaStats | null>(null);

  const callRef = useRef<CallView | null>(null); const youRef = useRef<Role | null>(null);
  const sigRef = useRef<Signalling | null>(null);
  const pcRef = useRef<RTCPeerConnection | null>(null);
  const localRef = useRef<MediaStream | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const queue = useRef<RTCIceCandidateInit[]>([]);
  const chain = useRef<Promise<unknown>>(Promise.resolve());
  const mutedRef = useRef(false);
  const attempts = useRef(0); const discTimer = useRef(0); const watchdog = useRef(0); const dismissTimer = useRef(0);
  const negotiating = useRef(false);

  const setCall = useCallback((c: CallView | null, y?: Role | null) => { callRef.current = c; setCallState(c); if (y !== undefined) { youRef.current = y; setYou(y); } }, []);
  const send = (m: SigMsg) => sigRef.current?.send(m) ?? false;
  const serial = (fn: () => Promise<void>) => { chain.current = chain.current.then(fn).catch(e => console.warn("[rtc]", e)); };

  // ---------------------------------------------------------------- media
  const acquireMic = useCallback(async (): Promise<MediaStream> => {
    const cur = localRef.current;
    if (cur && cur.getAudioTracks().some(t => t.readyState === "live")) return cur;
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      throw { name: "Insecure" } as unknown;
    }
    const s = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }, video: false });
    s.getAudioTracks().forEach(t => { t.enabled = !mutedRef.current; });
    localRef.current = s; return s;
  }, []);
  const mic = useCallback(async (): Promise<MediaStream | null> => {
    try { const s = await acquireMic(); setMicIssue(null); return s; }
    catch (e) {
      if ((e as { name?: string })?.name === "Insecure") setMicIssue({ reason: "insecure", message: "Browsers only allow microphone access on HTTPS or localhost. Open this site over https:// (see docs/SETUP.md, “Two-laptop test”) and try again." });
      else setMicIssue(micError(e));
      return null;
    }
  }, [acquireMic]);

  const closePc = useCallback(() => {
    window.clearTimeout(discTimer.current); window.clearTimeout(watchdog.current);
    const pc = pcRef.current;
    if (pc) { pc.onicecandidate = pc.ontrack = pc.onconnectionstatechange = pc.oniceconnectionstatechange = null; try { pc.close(); } catch { /* already closed */ } }
    pcRef.current = null; queue.current = []; setPcState("new"); setStats(null);
    if (audioRef.current) audioRef.current.srcObject = null;
  }, []);
  const stopAll = useCallback(() => {
    closePc();
    localRef.current?.getTracks().forEach(t => t.stop()); localRef.current = null;       // release the microphone: the browser's recording indicator goes off
    mutedRef.current = false; setMuted(false); attempts.current = 0; negotiating.current = false; setMicIssue(null); setAudioBlocked(false);
  }, [closePc]);

  const failCall = useCallback(async (reason: "ice_failed" | "mic_unavailable" | "mic_denied" | "client_error" | "connect_timeout") => {
    const c = callRef.current; if (!c || !LIVE.includes(c.state)) return;
    try { const r = await api<{ call: CallView; you: Role }>(`/rtc/calls/${c.id}/fail`, { method: "POST", body: JSON.stringify({ reason }) }, { quiet: true }); applyServer(r.call, r.you); }
    catch { send({ type: "call.failed", call_id: c.id, reason }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function buildPc(callId: string, stream: MediaStream) {
    const cfg = await iceConfig();
    const pc = new RTCPeerConnection({ iceServers: cfg.iceServers, iceTransportPolicy: cfg.relay_only ? "relay" : "all" });
    pcRef.current = pc; queue.current = [];
    stream.getAudioTracks().forEach(t => pc.addTrack(t, stream));
    pc.oniceconnectionstatechange = () => dbg("ice", pc.iceConnectionState);
    pc.onicegatheringstatechange = () => dbg("gathering", pc.iceGatheringState);
    pc.onicecandidate = e => { dbg("local candidate", e.candidate?.type ?? "end", e.candidate?.protocol ?? ""); send({ type: "call.ice_candidate", call_id: callId, id: uid(), candidate: e.candidate ? e.candidate.toJSON() : null }); };
    pc.ontrack = e => {
      const a = audioRef.current; if (!a) return;
      a.srcObject = e.streams[0] ?? new MediaStream([e.track]);
      a.play().then(() => setAudioBlocked(false)).catch(() => setAudioBlocked(true));
    };
    pc.onconnectionstatechange = () => {
      if (pcRef.current !== pc) return;
      setPcState(pc.connectionState); dbg("pc", pc.connectionState);
      window.clearTimeout(discTimer.current);
      if (pc.connectionState === "connected") { window.clearTimeout(watchdog.current); attempts.current = 0; send({ type: "call.connected", call_id: callId }); }
      else if (pc.connectionState === "disconnected") discTimer.current = window.setTimeout(() => mediaLost(), 3000);
      else if (pc.connectionState === "failed") mediaLost();
    };
    return pc;
  }

  /** Initiator side: (re)create the offer. First attempt of a recovery is an ICE restart; later ones rebuild the connection from scratch. */
  async function startOffer(restart: boolean) {
    const c = callRef.current; if (!c || youRef.current !== c.initiated_by || !SIGNALLING.includes(c.state)) return;
    if (negotiating.current) return; negotiating.current = true;
    try {
      const stream = await mic(); if (!stream) { await failCall(micIssueRef.current?.reason === "mic_denied" ? "mic_denied" : "mic_unavailable"); return; }
      let pc = pcRef.current;
      if (!pc || pc.signalingState === "closed" || !restart) { closePc(); pc = await buildPc(c.id, stream); restart = false; }
      const offer = await pc.createOffer({ iceRestart: restart });
      await pc.setLocalDescription(offer);
      dbg("offer sent", restart ? "(ice restart)" : "");
      send({ type: "call.offer", call_id: c.id, id: uid(), restart, sdp: { type: "offer", sdp: offer.sdp ?? "" } });
      window.clearTimeout(watchdog.current);
      watchdog.current = window.setTimeout(() => { if (pcRef.current?.connectionState !== "connected") recover(); }, 20000);
    } finally { negotiating.current = false; }
  }
  function recover() {
    const c = callRef.current; if (!c || !SIGNALLING.includes(c.state)) return;
    if (youRef.current !== c.initiated_by) return;               // the caller drives renegotiation; the callee just reports
    attempts.current += 1;
    if (attempts.current > 3) { void failCall("ice_failed"); return; }
    window.setTimeout(() => serial(() => startOffer(attempts.current === 1)), 800);
  }
  function mediaLost() {
    const c = callRef.current; if (!c || !SIGNALLING.includes(c.state)) return;
    send({ type: "call.disconnected", call_id: c.id });
    recover();
  }

  async function onOffer(m: SigMsg) {
    const c = callRef.current; if (!c || c.id !== m.call_id) return;
    const stream = await mic(); if (!stream) { await failCall(micIssueRef.current?.reason === "mic_denied" ? "mic_denied" : "mic_unavailable"); return; }
    if (pcRef.current && !m.restart) closePc();
    const pc = pcRef.current ?? await buildPc(c.id, stream);
    await pc.setRemoteDescription({ type: "offer", sdp: m.sdp.sdp });
    for (const cand of queue.current.splice(0)) await pc.addIceCandidate(cand).catch(() => undefined);
    const ans = await pc.createAnswer(); await pc.setLocalDescription(ans);
    dbg("answer sent");
    send({ type: "call.answer", call_id: c.id, id: uid(), sdp: { type: "answer", sdp: ans.sdp ?? "" } });
  }
  async function onAnswer(m: SigMsg) {
    const pc = pcRef.current; if (!pc || pc.signalingState !== "have-local-offer") return;
    await pc.setRemoteDescription({ type: "answer", sdp: m.sdp.sdp });
    for (const cand of queue.current.splice(0)) await pc.addIceCandidate(cand).catch(() => undefined);
  }
  async function onCandidate(m: SigMsg) {
    if (!m.candidate) return;                                    // end-of-candidates marker
    const pc = pcRef.current;
    if (pc?.remoteDescription) await pc.addIceCandidate(m.candidate).catch(() => undefined); else queue.current.push(m.candidate);
  }

  // ---------------------------------------------------------------- state from the server
  const micIssueRef = useRef<MicIssue | null>(null); micIssueRef.current = micIssue;
  function applyServer(c: CallView, y: Role, fromRest = false) {
    const cur = callRef.current;
    if (fromRest && cur && cur.id === c.id && !TERMINAL.includes(c.state) && (RANK[c.state] ?? 0) < (RANK[cur.state] ?? 0)) return;   // a slow REST reply must not roll back a newer WebSocket event
    if (cur && cur.id !== c.id && LIVE.includes(cur.state) && TERMINAL.includes(c.state)) return;                                   // news about an older call
    setCall(c, y);
    if (!TERMINAL.includes(c.state)) void iceConfig().catch(() => undefined);      // warm the cache so the offer/answer is not delayed by a round trip
    if (TERMINAL.includes(c.state)) {
      stopAll();
      window.clearTimeout(dismissTimer.current);
      if (c.state === "ended" || c.state === "cancelled") dismissTimer.current = window.setTimeout(() => { if (callRef.current?.id === c.id) setCall(null, null); }, 10000);
    } else if (SIGNALLING.includes(c.state) && y === c.initiated_by && !pcRef.current) serial(() => startOffer(false));
  }
  const onMessage = useCallback((m: SigMsg) => {
    if (m.type.startsWith("call.")) dbg("ws", m.type, m.call?.state ?? "");
    switch (m.type) {
      case "session.ready": {
        if (m.call) {
          applyServer(m.call, m.you);
          if (SIGNALLING.includes(m.call.state) && m.you !== m.call.initiated_by) window.setTimeout(() => { if (!pcRef.current && callRef.current?.id === m.call.id) send({ type: "call.disconnected", call_id: m.call.id }); }, 2500);
        } else if (callRef.current && LIVE.includes(callRef.current.state)) {
          const id = callRef.current.id;                         // the call finished while we were offline: ask what happened instead of guessing
          api<{ call: CallView; you: Role }>(`/rtc/calls/${id}`, {}, { quiet: true }).then(r => applyServer(r.call, r.you)).catch(() => setCall(null, null));
        }
        break;
      }
      case "call.state": if (m.call) applyServer(m.call, m.you); break;
      case "call.offer": serial(() => onOffer(m)); break;
      case "call.answer": serial(() => onAnswer(m)); break;
      case "call.ice_candidate": serial(() => onCandidate(m)); break;
      case "chat.message": window.dispatchEvent(new CustomEvent("resolveiq:chat", { detail: m })); break;
      case "queue.changed": window.dispatchEvent(new Event("resolveiq:queue")); break;
      case "error": if (m.ref?.startsWith("call.") && m.code !== "not_found") setError(m.message); break;
      default:
        if (m.type.startsWith("call.")) {
          if (m.call) {                                          // lifecycle change recorded by the server
            window.clearTimeout(dismissTimer.current);
            applyServer(m.call, m.you);
          } else if (m.type === "call.disconnected" && callRef.current?.id === m.call_id) recover();      // the other side lost media
        }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ---------------------------------------------------------------- socket lifecycle
  useEffect(() => {
    if (!enabled) { sigRef.current?.stop(); sigRef.current = null; stopAll(); setCall(null, null); setSig("closed"); return; }
    const s = new Signalling(onMessage, setSig); sigRef.current = s; s.start();
    return () => { s.stop(); sigRef.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, user?.id]);
  useEffect(() => () => { stopAll(); }, [stopAll]);

  // duration: measured from the moment the server recorded "connected"
  useEffect(() => {
    if (call?.state !== "connected" || !call.connected_at) { setSeconds(call?.duration_s ?? 0); return; }
    const t0 = new Date(call.connected_at).getTime();
    const tick = () => setSeconds(Math.max(0, Math.floor((Date.now() - t0) / 1000)));
    tick(); const id = window.setInterval(tick, 1000); return () => window.clearInterval(id);
  }, [call?.state, call?.connected_at, call?.duration_s]);

  // real media statistics (bytes actually flowing, round trip, relay vs direct): the proof that audio is moving
  useEffect(() => {
    if (!call || !SIGNALLING.includes(call.state)) return;
    const id = window.setInterval(async () => {
      const pc = pcRef.current; if (!pc) return;
      try {
        const r = await pc.getStats(); let rx = 0, tx = 0, rtt: number | null = null, route: MediaStats["route"] = null; const types = new Map<string, string>();
        r.forEach(s => { if (s.type === "local-candidate") types.set(s.id, s.candidateType); });
        r.forEach(s => {
          if (s.type === "inbound-rtp" && s.kind === "audio") rx += s.bytesReceived ?? 0;
          if (s.type === "outbound-rtp" && s.kind === "audio") tx += s.bytesSent ?? 0;
          if (s.type === "candidate-pair" && s.nominated && s.state === "succeeded") { rtt = s.currentRoundTripTime != null ? Math.round(s.currentRoundTripTime * 1000) : null; route = types.get(s.localCandidateId) === "relay" ? "relay" : "direct"; }
        });
        setStats({ rxBytes: rx, txBytes: tx, rttMs: rtt, route, pc: pc.connectionState });
        // the server only says "connected" once both sides confirmed; re-confirm if our confirmation was cleared by a renegotiation
        if (callRef.current?.state === "connecting" && pc.connectionState === "connected") send({ type: "call.connected", call_id: callRef.current.id });
      } catch { /* closed */ }
    }, 2000);
    return () => window.clearInterval(id);
  }, [call?.id, call?.state]);

  // ---------------------------------------------------------------- actions
  const guard = async (fn: () => Promise<void>) => {
    setBusy(true); setError(null);
    try { await fn(); } catch (e) { setError(e instanceof ApiError ? e.message : "Something went wrong with the call."); } finally { setBusy(false); }
  };
  const act = async (path: string) => { const c = callRef.current; if (!c) return; const r = await api<{ call: CallView; you: Role }>(`/rtc/calls/${c.id}/${path}`, { method: "POST" }); applyServer(r.call, r.you, true); };

  const value: Voice = useMemo(() => ({
    call, you, sig, muted, seconds, busy, micIssue, audioBlocked, error, stats,
    label: describe(call, you, sig, pcState),
    requestCall: (escalationId) => guard(async () => {
      window.clearTimeout(dismissTimer.current);
      if (!(await mic())) return;                                // never ring someone when we cannot even speak
      const r = await api<{ call: CallView; you: Role }>("/rtc/calls", { method: "POST", body: JSON.stringify({ escalation_id: escalationId }) });
      applyServer(r.call, r.you, true);
    }),
    accept: () => guard(async () => { if (!(await mic())) return; await act("accept"); }),
    reject: () => guard(() => act("reject")),
    cancel: () => guard(() => act("cancel")),
    end: () => guard(async () => { const c = callRef.current; if (!c) return; await act("end"); }),
    toggleMute: () => { mutedRef.current = !mutedRef.current; setMuted(mutedRef.current); localRef.current?.getAudioTracks().forEach(t => { t.enabled = !mutedRef.current; }); },
    dismiss: () => { window.clearTimeout(dismissTimer.current); if (callRef.current && TERMINAL.includes(callRef.current.state)) setCall(null, null); setError(null); },
    retryMic: async () => { const s = await mic(); const c = callRef.current; if (s && c && SIGNALLING.includes(c.state)) { if (youRef.current === c.initiated_by) serial(() => startOffer(false)); } },
    resumeAudio: () => { audioRef.current?.play().then(() => setAudioBlocked(false)).catch(() => undefined); },
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }), [call, you, sig, muted, seconds, busy, micIssue, audioBlocked, error, stats, pcState]);

  return <Ctx.Provider value={value}>{children}<audio ref={audioRef} autoPlay playsInline data-testid="remote-audio" /></Ctx.Provider>;
}

function describe(call: CallView | null, you: Role | null, sig: SigState, pc: string): string {
  if (!call) return sig === "open" ? "Voice ready" : "Connecting to the call service…";
  const mine = you === call.initiated_by;
  switch (call.state) {
    case "requested": return "Starting the call…";
    case "waiting_for_admin": return "Waiting for a support agent to accept your request";
    case "ringing": return mine ? "Calling… waiting for them to answer" : "Incoming voice call";
    case "accepted": case "connecting": return pc === "connected" ? "Confirming the connection…" : "Connecting audio…";
    case "connected": return pc === "connected" && sig === "open" ? "Connected" : pc === "connected" ? "Connected · reconnecting to the call service…" : "Connection interrupted · reconnecting audio…";
    case "ended": return "Call ended";
    case "rejected": return "Call declined";
    case "cancelled": return "Call cancelled";
    case "failed": return `Call failed. ${FAIL_TEXT[call.failure_reason ?? ""] ?? ""}`.trim();
    default: return call.state;
  }
}
