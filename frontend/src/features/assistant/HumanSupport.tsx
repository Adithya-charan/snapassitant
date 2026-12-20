import { Mic, PhoneCall } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/primitives";
import { useVoice, LIVE } from "@/lib/rtc/voice";
import { CallbackForm } from "./parts";
import { MicHelp } from "@/features/call/CallUI";
import type { Escalation } from "@/lib/types";

/** The student's human-support card: status of the request plus the voice-call button. Same conversation, same ticket. */
export function HumanSupport({ escalation, onChange }: { escalation: Escalation; onChange: (e: Escalation) => void }) {
  const v = useVoice();
  const live = !!v.call && LIVE.includes(v.call.state) && v.call.escalation_id === escalation.id;
  const canCall = ["pending", "accepted"].includes(escalation.status) && escalation.transport !== "livekit";
  const agent = escalation.agent_name ?? "A support agent";
  return (
    <Card className="p-3 border-primary/40 text-sm grid gap-2" data-testid="escalation-status">
      {escalation.status === "pending" && <>
        <div className="font-bold">{escalation.agents_available ? "Notifying an available agent…" : "No agent is online right now"}</div>
        <p className="text-on-surface-variant">Your whole conversation is already attached — you won't need to repeat anything.</p></>}
      {escalation.status === "accepted" && <>
        <div className="font-bold" data-testid="human-joined">{agent} is helping you</div>
        <p className="text-on-surface-variant">They can see everything above. Type here to chat with them{escalation.transport === "livekit" ? "" : ", or start a voice call"}.</p></>}
      {escalation.status === "resolved" && <><div className="font-bold">Support marked this resolved</div><p className="text-on-surface-variant">If it comes back, tell me and I'll pick up where we left off.</p></>}
      {escalation.status === "callback" && <><div className="font-bold">Callback requested</div><p className="text-on-surface-variant">The ticket has everything: no need to repeat yourself.</p></>}
      {escalation.status === "expired" && <><div className="font-bold">Nobody picked up in time</div><CallbackForm escId={escalation.id} onDone={onChange} /></>}
      {canCall && !live && (
        <div className="grid gap-1.5">
          <Button size="sm" onClick={() => void v.requestCall(escalation.id)} disabled={v.busy || v.sig !== "open"} data-testid="request-voice-call">
            <Mic size={14} /> Request a voice call</Button>
          {v.busy && <span className="text-xs text-on-surface-muted" role="status">If your browser asks, choose “Allow” for the microphone…</span>}
          {v.sig !== "open" && <span className="text-xs text-on-surface-muted">Connecting to the call service…</span>}
          {escalation.status === "pending" && <span className="text-xs text-on-surface-muted">It will ring as soon as an agent accepts your request.</span>}
          {!v.call && <MicHelp />}
          {v.error && <span className="text-xs text-danger" role="alert">{v.error}</span>}
        </div>)}
      {live && <div className="flex items-center gap-2 text-on-surface-variant"><PhoneCall size={14} className="text-primary" /> Voice call: <b className="text-on-surface">{v.call!.state.replace(/_/g, " ")}</b></div>}
      {escalation.status === "pending" && <details><summary className="cursor-pointer text-link">Prefer a callback?</summary><CallbackForm escId={escalation.id} onDone={onChange} /></details>}
    </Card>
  );
}
