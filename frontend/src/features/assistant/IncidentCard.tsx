import { AlertTriangle, BookOpen, CheckCircle2, Circle, Loader2, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge, Card, ErrorNote } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import type { Incident } from "@/lib/types";
import { post } from "@/lib/types";

/** The student-facing side of an automatically detected problem: plain language, consent at each step, nothing hidden. */
export function IncidentCard({ inc, onChange, onDismiss, onOpenSupport }: { inc: Incident; onChange: () => void; onDismiss: () => void; onOpenSupport: () => void }) {
  const [busy, setBusy] = useState(false); const [err, setErr] = useState<string | null>(null);
  const call = async (path: string, body?: unknown) => {
    setBusy(true); setErr(null);
    try { await api(`/incidents/${inc.id}/${path}`, post(body)); onChange(); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "That didn't work. Please try again."); } finally { setBusy(false); }
  };
  const terminal = ["verified_resolved", "escalated", "unresolved"].includes(inc.status);
  const tone = inc.status === "verified_resolved" ? "text-success" : inc.status === "escalated" ? "text-primary" : "text-warning";
  return (
    <Card className="p-4 grid gap-3 border-primary/40" data-testid="incident-card" data-status={inc.status} role="region" aria-label="Automatically detected problem">
      <div className="flex items-start gap-2">
        {inc.status === "verified_resolved" ? <ShieldCheck size={20} className={tone} /> : <AlertTriangle size={20} className={tone} />}
        <div className="min-w-0 flex-1">
          <div className="font-bold leading-snug">{inc.title}</div>
          <div className="text-xs text-on-surface-muted flex flex-wrap gap-2 mt-0.5">{inc.confidence && <span>Confidence: {inc.confidence}</span>}{inc.simulated && <Badge tone="warning">SIMULATED test</Badge>}</div>
        </div>
      </div>
      <p className="text-on-surface-variant whitespace-pre-line" data-testid="incident-message">{inc.message}</p>

      {inc.status !== "detected" && inc.status !== "dismissed" && (
        <ol className="flex flex-wrap gap-x-3 gap-y-1 text-xs" aria-label="Progress">{inc.steps.map(s => (
          <li key={s.label} className={"inline-flex items-center gap-1 " + (s.done ? "text-success" : s.current ? "text-on-surface font-bold" : "text-on-surface-muted")}>
            {s.done ? <CheckCircle2 size={12} /> : s.current && inc.status === "investigating" ? <Loader2 size={12} className="animate-spin" /> : <Circle size={12} />}{s.label}</li>))}</ol>)}

      {!!inc.citations.length && <div className="grid gap-1 text-xs text-on-surface-variant">{inc.citations.slice(0, 3).map((c, i) => <div key={i} className="flex gap-1.5"><BookOpen size={12} className="mt-0.5 shrink-0" />{c.title}{c.section ? ` › ${c.section}` : ""}{c.sample ? " (sample content)" : ""}</div>)}</div>}

      <div className="flex flex-wrap gap-2">
        {inc.status === "detected" && (<>
          <Button size="sm" disabled={busy} onClick={() => call("respond", { response: "consent" })} data-testid="incident-yes">Yes, check it</Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => call("respond", { response: "browser" })} data-testid="incident-browser" title="A read-only automated browser opens this page as you, for about a minute. It can't click Submit, pay or change anything.">Check it, and look at the page</Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => call("respond", { response: "dismiss" })} data-testid="incident-no">No thanks</Button></>)}
        {inc.status === "awaiting_approval" && inc.proposed_action && (<>
          <Button size="sm" disabled={busy} onClick={() => call("approve", { action_id: inc.proposed_action!.id })} data-testid="incident-approve">{busy ? "Working…" : "Yes, fix it"}</Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => call("decline", { action_id: inc.proposed_action!.id })}>No, get me a person</Button></>)}
        {inc.status === "awaiting_verification" && (<>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => call("recheck")}>Check again</Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => call("escalate")}>Still broken: get me a person</Button></>)}
        {inc.status === "escalated" && <Button size="sm" variant="outline" onClick={onOpenSupport}>View my request</Button>}
        {terminal && <Button size="sm" variant="ghost" onClick={onDismiss}>Got it</Button>}
      </div>
      {err && <ErrorNote>{err}</ErrorNote>}
    </Card>
  );
}
