import { Mic, MicOff, Phone, PhoneCall, PhoneOff, Volume2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/primitives";
import { cn } from "@/lib/cn";
import { LIVE, TERMINAL, useVoice } from "@/lib/rtc/voice";

const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

export function MicHelp() {
  const { micIssue, retryMic } = useVoice();
  if (!micIssue) return null;
  return (
    <div role="alert" data-testid="mic-issue" className="rounded-sm border border-warning/50 bg-warning/10 p-3 text-sm grid gap-2">
      <div className="font-bold">{micIssue.reason === "mic_denied" ? "Microphone blocked" : micIssue.reason === "insecure" ? "Microphone needs a secure page" : "Microphone problem"}</div>
      <p className="text-on-surface-variant">{micIssue.message}</p>
      {micIssue.reason !== "insecure" && <Button size="sm" variant="outline" onClick={() => void retryMic()}>Retry microphone</Button>}
    </div>
  );
}

/** Rings on any page (student site, support page, agent console) when the other person calls. */
export function IncomingCall() {
  const v = useVoice();
  const c = v.call;
  if (!c || c.state !== "ringing" || v.you === c.initiated_by) return null;
  const who = v.you === "student" ? (c.admin?.name ?? "Support") : (c.student?.name ?? "Student");
  return (
    <div role="alertdialog" aria-label="Incoming voice call" data-testid="incoming-call"
      className="fixed z-[60] top-4 left-1/2 -translate-x-1/2 w-[min(92vw,380px)] rounded-xl border border-primary bg-surface shadow-pink p-4 grid gap-3 animate-[fadeIn_.2s]">
      <div className="flex items-center gap-3">
        <span className="h-11 w-11 rounded-full bg-primary text-on-primary grid place-items-center animate-pulse"><PhoneCall size={20} /></span>
        <div className="min-w-0"><div className="font-bold truncate">{who}</div><div className="text-sm text-on-surface-variant">{v.you === "student" ? "Support is calling you" : "wants to talk by voice"}</div></div>
      </div>
      <MicHelp />
      {v.busy && <p className="text-xs text-on-surface-muted" role="status">If your browser asks, choose “Allow” for the microphone…</p>}
      {v.error && <p className="text-sm text-danger" role="alert">{v.error}</p>}
      <div className="flex gap-2">
        <Button variant="outline" className="flex-1" disabled={v.busy} onClick={() => void v.reject()} data-testid="call-decline"><PhoneOff size={16} /> Decline</Button>
        <Button className="flex-1" disabled={v.busy} onClick={() => void v.accept()} data-testid="call-accept"><Phone size={16} /> Accept</Button>
      </div>
    </div>
  );
}

/** The always-visible call status: honest state, timer, mute, end. Same component for student and admin. */
export function ActiveCall() {
  const v = useVoice();
  const c = v.call;
  if (!c) return null;
  const live = LIVE.includes(c.state); const done = TERMINAL.includes(c.state);
  if (c.state === "ringing" && v.you !== c.initiated_by) return null;      // the incoming-call dialog owns this moment
  const peer = v.you === "student" ? (c.admin?.name ?? "Support agent") : (c.student?.name ?? "Student");
  const connected = c.state === "connected";
  const tone = connected ? "success" : done ? (c.state === "failed" ? "danger" : "neutral") : "warning";
  return (
    <section aria-label="Voice call" data-testid="call-pill" data-state={c.state} data-rx={v.stats?.rxBytes ?? 0} data-tx={v.stats?.txBytes ?? 0} data-route={v.stats?.route ?? ""}
      className="fixed z-[55] left-3 bottom-3 md:left-6 md:bottom-6 w-[min(92vw,340px)] rounded-xl border border-outline-strong bg-surface shadow-card p-3 grid gap-2.5">
      <div className="flex items-center gap-2">
        <Badge tone={tone}>{connected ? <Volume2 size={14} /> : <Phone size={14} />}<span data-testid="call-state">{c.state.replace(/_/g, " ")}</span></Badge>
        <span className="font-bold truncate mr-auto">{peer}</span>
        {connected && <span className="font-mono text-sm tabular-nums" data-testid="call-timer" aria-label="Call duration">{mmss(v.seconds)}</span>}
        {done && <button aria-label="Dismiss" onClick={v.dismiss} className="text-on-surface-muted hover:text-on-surface"><X size={16} /></button>}
      </div>
      <p className="text-sm text-on-surface-variant" role="status" aria-live="polite" data-testid="call-label">{v.label}{done && c.state === "ended" && c.duration_s != null ? ` · ${mmss(c.duration_s)}` : ""}</p>
      {v.sig !== "open" && live && <p className="text-xs text-warning" role="status">Reconnecting to the call service… your call is kept for a short time.</p>}
      <MicHelp />
      {v.audioBlocked && <Button size="sm" variant="outline" onClick={v.resumeAudio}><Volume2 size={14} /> Tap to hear the other person</Button>}
      {v.error && <p className="text-sm text-danger" role="alert">{v.error}</p>}
      {connected && v.stats && <p className="text-xs text-on-surface-muted" data-testid="call-stats">{v.stats.route === "relay" ? "via relay (TURN)" : v.stats.route === "direct" ? "direct" : ""}{v.stats.rttMs != null ? ` · ${v.stats.rttMs} ms` : ""}</p>}
      {live && (
        <div className="flex gap-2">
          {["accepted", "connecting", "connected"].includes(c.state) && (
            <Button variant="outline" onClick={v.toggleMute} aria-pressed={v.muted} data-testid="call-mute" className={cn("flex-1", v.muted && "border-warning text-warning")}>
              {v.muted ? <MicOff size={16} /> : <Mic size={16} />} {v.muted ? "Unmute" : "Mute"}</Button>)}
          {["requested", "waiting_for_admin", "ringing"].includes(c.state)
            ? <Button variant="outline" className="flex-1" disabled={v.busy} onClick={() => void v.cancel()} data-testid="call-cancel"><PhoneOff size={16} /> Cancel call</Button>
            : <Button variant="danger" className="flex-1" disabled={v.busy} onClick={() => void v.end()} data-testid="call-end"><PhoneOff size={16} /> End call</Button>}
        </div>)}
    </section>
  );
}

export function CallOverlay() { return <><IncomingCall /><ActiveCall /></>; }
