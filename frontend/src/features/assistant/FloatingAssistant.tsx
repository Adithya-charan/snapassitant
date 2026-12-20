import { LifeBuoy, PhoneCall, Plus, Send, Settings2, Sparkles, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { IncidentCard } from "./IncidentCard";
import { ModelSelect } from "./ModelSelect";
import { HumanSupport } from "./HumanSupport";
import { Bubble, STATUS_LABEL } from "./parts";
import { Button } from "@/components/ui/button";
import { Badge, Card, ErrorNote, Spinner } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { announceFixed } from "@/lib/assistantBus";
import { useAuth } from "@/lib/auth";
import { usePoll } from "@/lib/hooks";
import { currentPage, pageFacts, active as monitoring } from "@/lib/monitor";
import { onChat } from "@/lib/rtc/voice";
import { post, type ConversationDetail, type Escalation, type Incident, type Message, type SendResult } from "@/lib/types";

const KEY = "resolveiq_conv";
const FEATURE_LABEL: Record<string, string> = { home: "Home", courses: "Courses", course: "Course", lesson: "Lesson player", roadmaps: "Roadmaps", compiler: "Online compiler", "mock-interview": "AI mock interview", "interview-prep": "Interview prep", "mock-test": "Mock tests", resume: "Resume & ATS", snappie: "Snappie AI", events: "Events", jobs: "Jobs", community: "Community", profile: "Dashboard" };
const hidden = () => { try { return new Set<string>(JSON.parse(localStorage.getItem("resolveiq_hidden_inc") ?? "[]")); } catch { return new Set<string>(); } };

export function FloatingAssistant() {
  const { user } = useAuth();
  const nav = useNavigate();
  const [open, setOpen] = useState(false); const [view, setView] = useState<"chat" | "settings">("chat");
  const [conv, setConv] = useState<ConversationDetail | null>(null);
  const [busy, setBusy] = useState(false); const [err, setErr] = useState<string | null>(null); const [draft, setDraft] = useState("");
  const [gone, setGone] = useState<Set<string>>(hidden());
  const end = useRef<HTMLDivElement>(null);
  const isStudent = user?.role === "student";

  // ---- automatically detected problems (only for students who agreed to monitoring)
  const { data: incs, reload: reloadInc } = usePoll<{ items: Incident[] }>(isStudent && user?.diagnostics_consent ? "/incidents/mine" : null, 5000);
  const visible = (incs?.items ?? []).filter(i => !gone.has(i.id + i.status) && i.status !== "dismissed");
  const needsYou = visible.some(i => ["detected", "awaiting_approval"].includes(i.status));
  // when ResolveIQ verifies a fix, tell the page so a lesson that was blocked re-checks itself
  const verifiedKey = (incs?.items ?? []).filter(i => i.status === "verified_resolved").map(i => i.id).join(",");
  const seenFixed = useRef(verifiedKey);
  useEffect(() => { if (verifiedKey && verifiedKey !== seenFixed.current) announceFixed(); seenFixed.current = verifiedKey; }, [verifiedKey]);
  const dismissInc = (i: Incident) => { const g = new Set(gone); g.add(i.id + i.status); localStorage.setItem("resolveiq_hidden_inc", JSON.stringify([...g].slice(-50))); setGone(g); };

  const load = useCallback(async (id: string) => {
    try { setConv(await api<ConversationDetail>(`/conversations/${id}`)); } catch { sessionStorage.removeItem(KEY); setConv(null); }
  }, []);
  useEffect(() => { const id = sessionStorage.getItem(KEY); if (id && isStudent) void load(id); }, [isStudent, load]);
  useEffect(() => { if (open) end.current?.scrollIntoView({ behavior: "smooth" }); }, [conv?.messages.length, busy, open, incs]);

  // messages from the support agent (and call notes) arrive over the signalling socket, in the same conversation
  useEffect(() => onChat((cid, m) => setConv(c => c && c.id === cid && !c.messages.some(x => x.id === m.id) ? { ...c, messages: [...c.messages, m] } : c)), []);

  const ensure = async (): Promise<string> => {
    if (conv) return conv.id;
    const c = await api<ConversationDetail>("/conversations", post());
    sessionStorage.setItem(KEY, c.id); setConv({ ...c, messages: [] }); return c.id;
  };
  const apply = (r: SendResult) => setConv(c => c && { ...c, messages: [...c.messages, ...r.messages], issue: r.issue ?? c.issue, escalation: r.escalation ?? c.escalation });

  const send = useCallback(async (text: string) => {
    if (!text.trim() || busy) return;
    setBusy(true); setErr(null);
    const optimistic: Message = { id: "tmp-" + Date.now(), role: "student", content: text, created_at: new Date().toISOString() };
    try {
      const id = await ensure();
      setConv(c => c && { ...c, messages: [...c.messages, optimistic] }); setDraft("");
      const pc = currentPage();
      const r = await api<SendResult>(`/conversations/${id}/messages`, post({ content: text, page_context: { feature: pc.feature, path: pc.path, label: pc.label, facts: pageFacts() } }), { timeoutMs: 120000 });
      setConv(c => c && { ...c, messages: c.messages.filter(m => m.id !== optimistic.id) }); apply(r);
    } catch (e) {
      setConv(c => c && { ...c, messages: c.messages.filter(m => m.id !== optimistic.id) }); setDraft(text);
      setErr(e instanceof ApiError ? e.message : "Message failed. Please try again.");
    } finally { setBusy(false); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy, conv]);

  // pages can open the assistant with a ready-made message ("Ask ResolveIQ")
  useEffect(() => {
    const h = (e: Event) => { const m = (e as CustomEvent<{ message?: string }>).detail?.message; setOpen(true); setView("chat"); if (m) void send(m); };
    window.addEventListener("resolveiq:open", h); return () => window.removeEventListener("resolveiq:open", h);
  }, [send]);

  const outcome = async (stepId: string, o: "succeeded" | "failed") => {
    if (!conv || busy) return; setBusy(true); setErr(null);
    try { apply(await api<SendResult>(`/conversations/${conv.id}/steps/${stepId}/outcome`, post({ outcome: o }))); } catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't save that."); } finally { setBusy(false); }
  };
  const human = async () => {
    setBusy(true); setErr(null);
    try { const id = await ensure(); const esc = await api<Escalation>("/escalations", post({ conversation_id: id })); await load(id); setConv(c => c && { ...c, escalation: esc }); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't reach support."); } finally { setBusy(false); }
  };

  const esc = conv?.escalation ?? null;
  const { data: liveEsc } = usePoll<Escalation>(esc && ["pending", "accepted"].includes(esc.status) ? `/escalations/${esc.id}` : null, 3000);
  const escalation = liveEsc ?? esc;
  const latestStep = [...(conv?.messages ?? [])].reverse().find(m => m.meta?.step)?.meta?.step?.step_id ?? null;
  const pc = currentPage();

  if (user && !isStudent) return null;                      // staff use the agent console
  return (
    <>
      {!open && needsYou && <button onClick={() => setOpen(true)} className="fixed z-40 bottom-24 right-4 md:right-6 max-w-[260px] rounded-md bg-surface border border-primary px-3 py-2 text-left text-sm shadow-card animate-[fadeIn_.2s]" data-testid="assistant-nudge">
        <strong>We noticed a problem.</strong> Want ResolveIQ to look into it?</button>}
      <button onClick={() => setOpen(o => !o)} aria-label={open ? "Close ResolveIQ assistant" : "Open ResolveIQ assistant"} aria-expanded={open} data-testid="assistant-launcher"
        className="fixed z-50 bottom-4 right-4 md:bottom-6 md:right-6 h-14 w-14 rounded-full bg-primary text-on-primary shadow-pink grid place-items-center hover:brightness-110 transition">
        {open ? <X size={24} /> : <LifeBuoy size={26} />}{needsYou && !open && <span className="absolute -top-0.5 -right-0.5 h-4 w-4 rounded-full bg-warning border-2 border-background" aria-hidden />}
      </button>

      {open && (
        <section role="dialog" aria-label="ResolveIQ assistant" data-testid="assistant-panel"
          className="fixed z-50 inset-0 md:inset-auto md:bottom-24 md:right-6 md:w-[420px] md:h-[min(680px,calc(100vh-8rem))] flex flex-col bg-background md:rounded-xl border border-outline-strong shadow-card overflow-hidden">
          <header className="flex items-center gap-2 px-4 py-3 border-b border-outline bg-surface-low">
            <Sparkles size={18} className="text-primary" />
            <div className="mr-auto min-w-0"><div className="font-bold leading-tight">ResolveIQ</div>
              <div className="text-xs text-on-surface-muted truncate" data-testid="assistant-context">Looking at: {FEATURE_LABEL[pc.feature] ?? "this page"}{monitoring() ? " · watching for problems" : ""}</div></div>
            <Button size="icon" variant="ghost" aria-label="Settings" onClick={() => setView(v => (v === "chat" ? "settings" : "chat"))}><Settings2 size={18} /></Button>
            <Button size="icon" variant="ghost" aria-label="New chat" title="New chat" onClick={() => { sessionStorage.removeItem(KEY); setConv(null); setErr(null); }}><Plus size={18} /></Button>
            <Button size="icon" variant="ghost" aria-label="Close" onClick={() => setOpen(false)} className="md:hidden"><X size={18} /></Button>
          </header>

          {!user ? (
            <div className="flex-1 grid place-items-center p-6 text-center"><div className="grid gap-3 justify-items-center"><LifeBuoy size={32} className="text-primary" /><h2 className="text-xl font-bold">Sign in for help</h2>
              <p className="text-on-surface-variant">ResolveIQ needs to know who you are to see your course access and remember what you've tried.</p><Link to="/login"><Button onClick={() => setOpen(false)}>Sign in</Button></Link></div></div>
          ) : view === "settings" ? (
            <div className="flex-1 overflow-y-auto p-4 grid gap-4 content-start"><h2 className="font-bold text-lg">Assistant settings</h2><ModelSelect />
              <Card className="p-3 text-sm text-on-surface-variant"><div className="font-bold text-on-surface mb-1">Problem detection: {user.diagnostics_consent ? "on" : "off"}</div>Change this in <Link className="underline text-link" to="/dashboard" onClick={() => setOpen(false)}>your dashboard</Link>.</Card>
              <Button variant="outline" onClick={() => setView("chat")}>Back to chat</Button></div>
          ) : (<>
            <div className="flex-1 overflow-y-auto p-4 flex flex-col gap-3" aria-live="polite">
              {visible.map(i => <IncidentCard key={i.id} inc={i} onChange={reloadInc} onDismiss={() => dismissInc(i)} onOpenSupport={() => { setOpen(false); nav(`/student${conv ? `?c=${conv.id}` : ""}`); }} />)}
              {(!conv || conv.messages.length === 0) && (
                <div className="grid gap-3 text-center py-6"><p className="text-on-surface-variant">Hi {user.name.split(" ")[0]}! Tell me what's wrong. I can see you're on <strong>{FEATURE_LABEL[pc.feature] ?? "this page"}</strong>, so you don't have to explain where.</p>
                  <div className="flex flex-wrap gap-2 justify-center">{["My video isn't playing", "I can't submit my test", "My resume won't generate", "Snappie isn't answering"].map(t => <button key={t} onClick={() => send(t)} className="rounded-sm bg-surface-high border border-outline-strong px-3 h-9 text-sm font-semibold hover:bg-surface">{t}</button>)}</div></div>)}
              {conv?.messages.map(m => <Bubble key={m.id} m={m} onOutcome={outcome} latestStepId={latestStep} busy={busy} />)}
              {busy && <div className="text-sm text-on-surface-variant flex items-center gap-2" role="status"><Spinner label="Thinking" /> {escalation?.status === "accepted" ? "Sending to your support agent…" : "Checking the help articles…"}</div>}
              {escalation && <HumanSupport escalation={escalation} onChange={e => setConv(c => c && { ...c, escalation: e })} />}
              {conv?.issue && <div className="flex items-center gap-2 text-xs text-on-surface-muted">Issue status: <Badge tone={(STATUS_LABEL[conv.issue.status] ?? STATUS_LABEL.open).tone}>{(STATUS_LABEL[conv.issue.status] ?? STATUS_LABEL.open).text}</Badge></div>}
              <div ref={end} />
            </div>
            <footer className="p-3 border-t border-outline grid gap-2">
              {err && <ErrorNote>{err}</ErrorNote>}
              <form className="flex gap-2" onSubmit={e => { e.preventDefault(); void send(draft); }}>
                <label className="sr-only" htmlFor="fa-msg">Message</label>
                <input id="fa-msg" data-testid="assistant-input" value={draft} onChange={e => setDraft(e.target.value)} placeholder="Describe the problem…" maxLength={2000} autoComplete="off"
                  className="flex-1 min-w-0 h-11 rounded-sm bg-surface-low border border-outline-strong px-3 text-base placeholder:text-on-surface-muted focus:border-primary outline-none" />
                <Button type="submit" size="icon" disabled={busy || !draft.trim()} aria-label="Send"><Send size={18} /></Button>
              </form>
              <div className="flex items-center justify-between text-xs text-on-surface-muted">
                <Link to="/student" onClick={() => setOpen(false)} className="hover:text-on-surface underline">Full support page (voice, history)</Link>
                <button className="inline-flex items-center gap-1 hover:text-on-surface disabled:opacity-50" onClick={human} disabled={busy || !!(escalation && ["pending", "accepted", "callback"].includes(escalation.status))}><PhoneCall size={12} /> Talk to a human</button>
              </div>
            </footer>
          </>)}
        </section>)}
    </>
  );
}
