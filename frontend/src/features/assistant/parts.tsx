import { BookOpen, CheckCircle2, XCircle } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Badge, Card, ErrorNote } from "@/components/ui/primitives";
import { RichText } from "@/components/ui/RichText";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/cn";
import { post, type Escalation, type Issue, type Message } from "@/lib/types";

export const STATUS_LABEL: Record<string, { text: string; tone: "neutral" | "warning" | "success" | "primary" }> = {
  open: { text: "Looking into it", tone: "warning" }, troubleshooting: { text: "Troubleshooting", tone: "warning" },
  resolved: { text: "Resolved", tone: "success" }, escalated: { text: "With a human agent", tone: "primary" },
};

export function Bubble({ m, onOutcome, latestStepId, busy }: { m: Message; onOutcome: (stepId: string, o: "succeeded" | "failed") => void; latestStepId: string | null; busy: boolean }) {
  if (m.role === "system") return <div className="text-center text-sm text-on-surface-variant py-1">{m.content}</div>;
  const mine = m.role === "student";
  const human = m.role === "agent";
  const step = m.meta?.step;
  return (
    <div className={mine ? "flex justify-end" : "flex justify-start"}>
      <div className={cn("max-w-[88%] px-4 py-3 text-[17px] leading-relaxed font-medium rounded-lg", mine ? "bg-secondary rounded-br-sm" : human ? "bg-primary/10 border border-primary/40 rounded-bl-sm" : "bg-surface border border-outline rounded-bl-sm")}>
        {human && <div className="text-xs font-bold text-primary mb-0.5" data-testid="agent-label">{m.meta?.agent_name ?? "Support agent"} · human</div>}
        <RichText text={m.content} />
        {step && step.step_id === latestStepId && (
          <div className="mt-3 flex gap-2 flex-wrap">
            <Button size="sm" variant="outline" disabled={busy} onClick={() => onOutcome(step.step_id, "succeeded")}><CheckCircle2 size={14} /> It worked</Button>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => onOutcome(step.step_id, "failed")}><XCircle size={14} /> Didn't work</Button>
          </div>
        )}
        {!!m.sources?.length && (
          <div className="mt-3 flex flex-col gap-1 text-sm text-on-surface-variant">
            {m.sources.map(s => <div key={s.chunk_id} className="flex items-start gap-2"><BookOpen size={14} className="mt-0.5 shrink-0" /><span>{s.title} › {s.section.split(" > ").slice(-1)[0]}{s.sample ? " (sample content)" : ""}</span></div>)}
          </div>
        )}
      </div>
    </div>
  );
}

export function CallbackForm({ escId, onDone }: { escId: string; onDone: (e: Escalation) => void }) {
  const [phone, setPhone] = useState(""); const [when, setWhen] = useState(""); const [err, setErr] = useState<string | null>(null); const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr(null);
    try { onDone(await api<Escalation>(`/escalations/${escId}/callback`, post({ phone, preferred_time: when || null }))); }
    catch (x) { setErr(x instanceof ApiError ? x.message : "Couldn't request a callback."); } finally { setBusy(false); }
  };
  const inp = "h-11 rounded-sm bg-surface-low border border-outline-strong px-3 text-[15px] focus:border-primary outline-none";
  return (
    <form onSubmit={submit} className="flex flex-wrap gap-2 items-end mt-3">
      <label className="text-sm font-semibold flex flex-col gap-1">Phone<input className={inp} value={phone} onChange={e => setPhone(e.target.value)} inputMode="tel" placeholder="+91 98765 43210" required /></label>
      <label className="text-sm font-semibold flex flex-col gap-1">Best time<input className={inp} value={when} onChange={e => setWhen(e.target.value)} placeholder="Tomorrow 10am" /></label>
      <Button type="submit" disabled={busy || phone.length < 7}>Request callback</Button>
      {err && <div className="w-full"><ErrorNote>{err}</ErrorNote></div>}
    </form>
  );
}


export function IssuePanel({ issue, status }: { issue: Issue | null; status: { text: string; tone: "neutral" | "warning" | "success" | "primary" } | null }) {
  return (
    <>
      <h2 className="text-base font-bold">Your issue</h2>
        <Card className="p-4 flex flex-col gap-3">
          <div className="flex items-center justify-between"><span className="text-sm text-on-surface-variant">Status</span>{status ? <Badge tone={status.tone}>{status.text}</Badge> : <Badge>No active issue</Badge>}</div>
          {issue?.title && <div className="text-sm">{issue.title}</div>}
          {issue?.attempts.length ? (
            <div><div className="text-sm font-bold mb-1">What we've tried</div>
              {issue.attempts.map(a => (
                <div key={a.step_id} className="flex items-start gap-2 text-sm text-on-surface-variant py-0.5">
                  {a.outcome === "failed" ? <XCircle size={14} className="mt-0.5 text-danger shrink-0" /> : a.outcome === "succeeded" ? <CheckCircle2 size={14} className="mt-0.5 text-success shrink-0" /> : <span className="mt-1.5 h-2 w-2 rounded-full bg-warning shrink-0" />}
                  <span>{a.step_text}{a.user_reported ? " (you told us)" : ""}</span>
                </div>))}
            </div>) : <div className="text-sm text-on-surface-variant">Steps you've tried will appear here, so you never repeat yourself.</div>}
        </Card>
    </>
  );
}

