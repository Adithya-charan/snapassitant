import { Check, CheckCircle2, Clock, Inbox, Mic, Phone, PhoneCall, PhoneOff, Send, UserCheck, XCircle } from "lucide-react";
import { Link } from "react-router-dom";
import { IncidentDetail } from "./IncidentsPage";
import { Suspense, lazy, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge, Card, EmptyState, ErrorNote, Spinner } from "@/components/ui/primitives";
import { RichText } from "@/components/ui/RichText";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/cn";
import { useAuth } from "@/lib/auth";
import { usePoll } from "@/lib/hooks";
import { MicHelp } from "@/features/call/CallUI";
import { LIVE, onChat, onQueueChanged, useVoice } from "@/lib/rtc/voice";
import { post, put, type Context, type Queue, type QueueCard } from "@/lib/types";

const CallRoom = lazy(() => import("@/features/call/CallRoom").then(m => ({ default: m.CallRoom })));

type Status = "available" | "busy" | "away" | "offline";
const STATUS: { v: Status; l: string; tone: "success" | "warning" | "neutral" }[] = [
  { v: "available", l: "Available", tone: "success" }, { v: "busy", l: "Busy", tone: "warning" }, { v: "away", l: "Away", tone: "warning" }, { v: "offline", l: "Offline", tone: "neutral" }];

function CaseTools({ data, reload }: { data: Context; reload: () => void }) {
  const v = useVoice();
  const [text, setText] = useState(""); const [sending, setSending] = useState(false);
  const [note, setNote] = useState(""); const [resolving, setResolving] = useState(false); const [err, setErr] = useState<string | null>(null);
  const live = !!v.call && LIVE.includes(v.call.state) && v.call.escalation_id === data.escalation_id;
  const send = async (e: React.FormEvent) => {
    e.preventDefault(); if (!text.trim()) return; setSending(true); setErr(null);
    try { await api(`/agent/escalations/${data.escalation_id}/messages`, post({ content: text })); setText(""); reload(); }
    catch (x) { setErr(x instanceof ApiError ? x.message : "Couldn't send."); } finally { setSending(false); }
  };
  const resolve = async () => {
    setErr(null);
    try { await api(`/agent/escalations/${data.escalation_id}/resolve`, post({ note })); setResolving(false); setNote(""); reload(); }
    catch (x) { setErr(x instanceof ApiError ? x.message : "Couldn't resolve."); }
  };
  return (
    <div className="grid gap-3" data-testid="case-tools">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={data.student_online ? "success" : "neutral"}>{data.student_online ? "Student online" : "Student offline"}</Badge>
        <Button size="sm" disabled={live || v.busy || v.sig !== "open"} onClick={() => void v.requestCall(data.escalation_id)} data-testid="start-voice-call"><Mic size={14} /> Start voice call</Button>
        <Button size="sm" variant="outline" onClick={() => setResolving(r => !r)} data-testid="mark-resolved"><CheckCircle2 size={14} /> Mark resolved</Button>
        {v.sig !== "open" && <span className="text-xs text-on-surface-muted">Call service reconnecting… chat still works.</span>}
      </div>
      {!v.call && <MicHelp />}
      {v.error && !live && <ErrorNote>{v.error}</ErrorNote>}
      {resolving && <div className="grid gap-2 rounded-sm border border-outline p-3"><label className="text-sm font-semibold" htmlFor="res-note">Resolution note (saved on the ticket)</label>
        <textarea id="res-note" value={note} onChange={e => setNote(e.target.value)} rows={2} className="rounded-sm bg-surface-low border border-outline-strong p-2 text-[15px] focus:border-primary outline-none" />
        <div className="flex gap-2"><Button size="sm" disabled={note.trim().length < 5} onClick={resolve}>Resolve case</Button><Button size="sm" variant="ghost" onClick={() => setResolving(false)}>Cancel</Button></div></div>}
      <form onSubmit={send} className="flex gap-2">
        <label className="sr-only" htmlFor="agent-msg">Message to student</label>
        <input id="agent-msg" data-testid="agent-input" value={text} onChange={e => setText(e.target.value)} maxLength={4000} placeholder="Message the student (works with or without a call)…" autoComplete="off"
          className="flex-1 min-w-0 h-11 rounded-sm bg-surface-low border border-outline-strong px-3 text-base focus:border-primary outline-none" />
        <Button type="submit" size="icon" disabled={sending || !text.trim()} aria-label="Send message"><Send size={18} /></Button>
      </form>
      {err && <ErrorNote>{err}</ErrorNote>}
    </div>
  );
}

function ContextPanel({ escId, onClose }: { escId: string; onClose: () => void }) {
  const { data, error, reload } = usePoll<Context>(`/agent/escalations/${escId}/context`, 4000);
  useEffect(() => { const off = [onChat(() => reload()), onQueueChanged(() => reload())]; return () => off.forEach(f => f()); }, [reload]);
  if (error && !data) return <ErrorNote>{error}</ErrorNote>;
  if (!data) return <Spinner />;
  const a = data.account_facts;
  return (
    <Card className="p-5 flex flex-col gap-4" data-testid="case-panel">
      <div className="flex items-start gap-2"><div className="mr-auto"><h3 className="text-lg font-bold">{data.student.name}</h3><div className="text-sm text-on-surface-variant">{data.student_profile.email} · prefers {data.student_profile.language.toUpperCase()} · case {data.status}</div></div><Button size="sm" variant="ghost" onClick={onClose}>Close</Button></div>
      {data.status === "accepted" && <CaseTools data={data} reload={reload} />}
      <div className="rounded-sm bg-secondary/40 border border-secondary p-4"><div className="text-sm font-bold mb-1">AI summary</div><p className="text-[15px] text-on-surface-variant leading-relaxed">{data.summary}</p></div>
      {data.incident && (
        <div className="rounded-sm border border-primary/40 p-4 grid gap-2" data-testid="context-incident">
          <div className="flex flex-wrap items-center gap-2"><div className="text-sm font-bold mr-auto">Automatically detected: {data.incident.title}</div>{data.incident.simulated && <Badge tone="warning">SIMULATED</Badge>}<Badge>{data.incident.confidence ?? "unresolved"}</Badge></div>
          {data.incident.hypotheses.filter(h => h.status !== "rejected").map(h => <div key={h.id} className="text-sm text-on-surface-variant"><Badge tone={h.status === "confirmed" ? "success" : "warning"}>{h.status}</Badge> {h.label}</div>)}
          {data.incident.attempts.map((a, i) => <div key={i} className="text-sm text-on-surface-variant">Tried: {a.label} → <b>{a.verdict}</b></div>)}
          {data.incident.escalation_reason && <div className="text-sm text-on-surface-variant">Escalated because: {data.incident.escalation_reason}</div>}
          <Link className="text-link underline text-sm w-fit" to={`/agent/incidents?id=${data.incident.id}`}>Full evidence, browser screenshot and agent trace</Link>
        </div>)}
      <div className="grid md:grid-cols-2 gap-3">
        <div className="rounded-sm bg-surface-low p-4"><div className="text-sm font-bold mb-2">Already tried</div>
          {data.tried_steps.length ? data.tried_steps.map(s => <div key={s.step} className="flex items-center gap-2 text-sm text-on-surface-variant py-0.5">{s.outcome === "failed" ? <XCircle size={14} className="text-danger" /> : <Clock size={14} />} {s.step}{s.reported_by_student ? " (student said)" : ""}</div>) : <div className="text-sm text-on-surface-variant">Nothing yet.</div>}</div>
        <div className="rounded-sm bg-surface-low p-4"><div className="text-sm font-bold mb-2">Platform data{a?.simulated ? " (simulated)" : ""}</div>
          {a ? <div className="text-sm text-on-surface-variant flex flex-col gap-0.5"><span>Payment: <b className="text-on-surface">{a.payment_status ?? "—"}</b>{a.amount_inr ? ` · ₹${a.amount_inr}` : ""}</span><span>Course: {a.course ?? "—"}</span><span>Access: <b className="text-on-surface">{a.access_status?.replace("_", " ") ?? "—"}</b></span></div> : <div className="text-sm text-on-surface-variant">No platform record linked.</div>}</div>
      </div>
      <div><div className="text-sm font-bold mb-2">Full conversation</div>
        <div className="flex flex-col gap-2 max-h-[340px] overflow-y-auto pr-1" data-testid="case-messages">{data.messages.map(m => (
          <div key={m.id} className={cn("text-[15px] rounded-sm px-3 py-2", m.role === "student" ? "bg-secondary/50 ml-8" : m.role === "system" ? "text-on-surface-variant text-sm text-center" : m.role === "agent" ? "bg-primary/10 border border-primary/30 mr-8" : "bg-surface-low mr-8")}>
            {m.role !== "system" && <div className="text-xs font-bold text-on-surface-variant mb-0.5">{m.role === "student" ? data.student.name : m.role === "agent" ? (m.meta?.agent_name ?? "Support agent") : "AI assistant"}</div>}<RichText text={m.content} /></div>))}</div></div>
    </Card>
  );
}

export function AgentDashboard() {
  const [status, setStatus] = useState<Status>("offline");
  const [err, setErr] = useState<string | null>(null);
  const [view, setView] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [callId, setCallId] = useState<{ id: string; peer: string } | null>(null);
  const { data: q, error, loading, reload } = usePoll<Queue>("/agent/queue", 2500);
  const prevCount = useRef(0);

  useEffect(() => { api<{ status: Status }>("/agent/me").then(m => setStatus(m.status)).catch(() => undefined); }, []);
  useEffect(() => { if (status !== "available") return; const id = window.setInterval(() => api("/agent/heartbeat", post()).catch(() => undefined), 20000); return () => clearInterval(id); }, [status]);
  useEffect(() => {  // visible + audible-less alert: tab title flashes while requests wait
    const n = q?.incoming.length ?? 0; const base = "ResolveIQ · Techsnap Support";
    document.title = n ? `(${n}) Incoming support request` : base;
    prevCount.current = n; return () => { document.title = base; };
  }, [q?.incoming.length]);

  async function changeStatus(s: Status) { try { await api("/agent/availability", put({ status: s })); setStatus(s); setErr(null); } catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't change status."); } }
  useEffect(() => onQueueChanged(() => void reload()), [reload]);
  const { user } = useAuth();
  const { data: team } = usePoll<{ id: string; name: string; status: string; you: boolean }[]>(user?.role === "admin" ? "/agent/agents" : null, 15000);
  async function assign(c: QueueCard, agentId: string) {
    setBusy(true); setErr(null);
    try { await api(`/agent/escalations/${c.escalation_id}/assign`, post({ agent_id: agentId || null })); setView(c.escalation_id); await reload(); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't assign."); await reload(); } finally { setBusy(false); }
  }
  async function accept(c: QueueCard) {
    setBusy(true); setErr(null);
    try { const r = await api<{ call_id: string | null; call_status: string | null; end_reason?: string; transport?: string }>(`/agent/escalations/${c.escalation_id}/accept`, post());
      if (r.transport === "webrtc") { setView(c.escalation_id); }
      else if (r.call_status === "failed") setErr(`Accepted, but the call room couldn't be created (${r.end_reason}). Contact the student by callback.`);
      else { setCallId({ id: r.call_id ?? "", peer: c.student.name }); setView(c.escalation_id); setStatus("busy"); }
      await reload(); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't accept."); await reload(); } finally { setBusy(false); }
  }
  async function decline(c: QueueCard) { try { await api(`/agent/escalations/${c.escalation_id}/reject`, post()); await reload(); } catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't decline."); } }
  const cur = STATUS.find(s => s.v === status)!;
  const active = q?.active.find(a => a.call_id && (a.call_status === "ringing" || a.call_status === "active") && !callId);
  const cases = (q?.active ?? []).filter(a => a.status === "accepted");

  const Card_ = (c: QueueCard, kind: "incoming" | "callback") => (
    <Card key={c.escalation_id} className={cn("p-5", kind === "incoming" && "border-primary/40 shadow-pink")}>
      <div className="flex items-start gap-3 flex-wrap">
        <div className="min-w-0 mr-auto">
          <div className="flex items-center gap-2 mb-1 flex-wrap"><Badge tone={kind === "incoming" ? "danger" : "warning"}>{kind === "incoming" ? "Support request" : "Callback requested"}</Badge>{kind === "incoming" && c.call_status && ["waiting_for_admin", "ringing"].includes(c.call_status) && <Badge tone="danger"><PhoneCall size={14} /> Student wants a voice call</Badge>}{c.category && <Badge tone="primary">{c.category.replace("_", " ")}</Badge>}<Badge>{c.reason.replace("_", " ")}</Badge></div>
          <h3 className="text-lg font-bold">{c.student.name}</h3>
        </div>
        {kind === "incoming" && <div className="flex gap-2 flex-wrap">
          <Button variant="outline" onClick={() => decline(c)} data-testid="reject-request"><PhoneOff size={16} /> Reject request</Button>
          {team && <label className="sr-only" htmlFor={"as-" + c.escalation_id}>Assign to</label>}
          {team && <select id={"as-" + c.escalation_id} defaultValue="" onChange={e => { if (e.target.value) void assign(c, e.target.value); }} className="h-11 rounded-btn bg-surface-high border border-outline-strong px-3 text-[15px] font-semibold" data-testid="assign-select"><option value="">Assign to…</option>{team.map(t => <option key={t.id} value={t.id}>{t.you ? "Me" : t.name} ({t.status})</option>)}</select>}
          <Button disabled={busy} onClick={() => accept(c)} data-testid="accept-request"><UserCheck size={16} /> Accept request</Button></div>}
      </div>
      <p className="mt-3 text-[15px] text-on-surface-variant leading-relaxed">{c.summary}</p>
      <button className="mt-2 text-sm text-link hover:underline underline-offset-4" onClick={() => setView(c.escalation_id)}>View full context</button>
    </Card>);

  return (
    <div className="h-full overflow-y-auto">
      <header className="flex flex-wrap items-center gap-3 px-6 py-4 border-b border-outline sticky top-0 bg-background/90 backdrop-blur z-10">
        <h1 className="text-2xl font-bold mr-auto">Support queue</h1>
        <Badge tone={cur.tone}>{cur.l}</Badge>
        <div role="group" aria-label="Availability" className="flex rounded-sm bg-surface-high p-1 gap-1">
          {STATUS.map(s => <button key={s.v} onClick={() => changeStatus(s.v)} aria-pressed={status === s.v} className={cn("h-9 px-3 rounded-xs text-sm font-semibold transition-colors duration-base", status === s.v ? "bg-primary text-on-primary" : "text-on-surface-variant hover:text-on-surface")}>{s.l}</button>)}
        </div>
      </header>
      <div className="p-6 grid gap-gutter lg:grid-cols-[1fr_340px]">
        <section className="flex flex-col gap-gutter min-w-0" aria-label="Requests">
          {(err || error) && <ErrorNote>{err || error}</ErrorNote>}
          {status !== "available" && <div className="text-sm text-on-surface-variant flex items-center gap-2"><Check size={14} /> You're {status}. Set yourself Available to receive support requests and calls.</div>}
          {active && callId?.id !== active.call_id && <Card className="p-4 flex items-center gap-3"><Badge tone="success">Active call</Badge><span className="mr-auto">{active.student.name}</span><Button onClick={() => setCallId({ id: active.call_id!, peer: active.student.name })}><PhoneCall size={16} /> Rejoin</Button></Card>}
          {callId && <Suspense fallback={<Spinner />}><CallRoom callId={callId.id} role="agent" peerName={callId.peer} onEnded={() => { setCallId(null); void changeStatus("available"); reload(); }} /></Suspense>}
          {loading && !q && <Spinner />}
          {cases.map(c => <Card key={c.escalation_id} className="p-4 flex items-center gap-3 flex-wrap" data-testid="active-case"><Badge tone="success">Your case</Badge><span className="mr-auto font-bold">{c.student.name}</span>
            {c.call_status && ["waiting_for_admin", "ringing", "accepted", "connecting", "connected"].includes(c.call_status) && <Badge tone="warning"><PhoneCall size={14} /> voice: {c.call_status.replace(/_/g, " ")}</Badge>}
            <Button size="sm" variant="outline" onClick={() => setView(c.escalation_id)}>Open case</Button></Card>)}
          {q?.incoming.map(c => Card_(c, "incoming"))}
          {q?.callbacks.map(c => Card_(c, "callback"))}
          {q && !q.incoming.length && !q.callbacks.length && !callId && !cases.length && <Card><EmptyState icon={<Inbox size={32} />} title="No incoming requests" body="Escalations and callbacks appear here with the full conversation, AI summary and everything the student already tried." /></Card>}
          {view && <ContextPanel escId={view} onClose={() => setView(null)} />}
        </section>
        <aside className="flex flex-col gap-gutter" aria-label="Today">
          <Card className="p-4"><div className="text-sm text-on-surface-variant">Waiting now</div><div className="text-3xl font-extrabold tracking-tight2">{q ? q.incoming.length : "—"}</div></Card>
          <Card className="p-4"><div className="text-sm text-on-surface-variant">Callbacks pending</div><div className="text-3xl font-extrabold tracking-tight2">{q ? q.callbacks.length : "—"}</div></Card>
          <Card className="p-4"><div className="text-sm text-on-surface-variant">Your open cases</div><div className="text-3xl font-extrabold tracking-tight2">{q ? q.active.length : "—"}</div></Card>
        </aside>
      </div>
    </div>
  );
}
