import { BookOpen, CheckCircle2, PhoneCall, Send, Sparkles, Volume2, XCircle } from "lucide-react";
import { Suspense, lazy, useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Badge, Card, EmptyState, ErrorNote, Spinner } from "@/components/ui/primitives";
import { RichText } from "@/components/ui/RichText";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/cn";
import { usePoll } from "@/lib/hooks";
import { post, type ConversationDetail, type Escalation, type Issue, type Message, type SendResult } from "@/lib/types";
import { VoiceButton } from "./VoiceButton";
import { Bubble, IssuePanel, STATUS_LABEL } from "@/features/assistant/parts";
import { HumanSupport } from "@/features/assistant/HumanSupport";
import { onChat } from "@/lib/rtc/voice";

const CallRoom = lazy(() => import("@/features/call/CallRoom").then(m => ({ default: m.CallRoom })));
const VoicePanel = lazy(() => import("./VoicePanel").then(m => ({ default: m.VoicePanel })));

const LANGS = [{ v: "en", l: "English" }, { v: "hi", l: "हिन्दी" }, { v: "te", l: "తెలుగు" }];
const TOPICS = ["I can't access my course", "Payment done but not enrolled", "My certificate is not generated", "I can't log in"];
export function AssistantPage() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const [conv, setConv] = useState<ConversationDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [lang, setLang] = useState(user?.language_pref ?? "en");
  const [inCall, setInCall] = useState(false);
  const [voiceMode, setVoiceMode] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const createdHere = useRef<string | null>(null);

  const open = useCallback(async (id: string) => {
    try { setConv(await api<ConversationDetail>(`/conversations/${id}`)); } catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't load the conversation."); } finally { setLoading(false); }
  }, []);

  useEffect(() => {
    const id = params.get("c");
    if (id) { if (createdHere.current === id) return; open(id); return; }
    setConv(null); setLoading(false);
  }, [params, open]);
  useEffect(() => onChat((cid, m) => setConv(c => c && c.id === cid && !c.messages.some(x => x.id === m.id) ? { ...c, messages: [...c.messages, m] } : c)), []);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [conv?.messages.length, busy]);

  const esc = conv?.escalation ?? null;
  const pollPath = esc && ["pending", "accepted"].includes(esc.status) ? `/escalations/${esc.id}` : null;
  const { data: liveEsc } = usePoll<Escalation>(pollPath, 2500);
  const escalation = liveEsc ?? esc;
  const issue: Issue | null = conv?.issue ?? null;

  async function ensureConversation(): Promise<string> {
    if (conv) return conv.id;
    const c = await api<ConversationDetail>("/conversations", post());
    createdHere.current = c.id;
    setParams({ c: c.id }, { replace: true });
    setConv({ ...c, messages: [] });
    setLoading(false);
    return c.id;
  }
  const apply = (r: SendResult) => setConv(c => c && { ...c, messages: [...c.messages, ...r.messages], issue: r.issue ?? c.issue, escalation: r.escalation ?? c.escalation, status: r.decision === "ESCALATE" ? "escalated" : c.status });

  async function sendText(text: string) {
    if (!text.trim() || busy) return;
    setBusy(true); setErr(null);
    const optimistic: Message = { id: "tmp-" + Date.now(), role: "student", content: text, created_at: new Date().toISOString() };
    try {
      const id = await ensureConversation();
      setConv(c => c && { ...c, messages: [...c.messages, optimistic] });
      setDraft("");
      const r = await api<SendResult>(`/conversations/${id}/messages`, post({ content: text }));
      setConv(c => c && { ...c, messages: c.messages.filter(m => m.id !== optimistic.id) });
      apply(r);
    } catch (e) {
      setConv(c => c && { ...c, messages: c.messages.filter(m => m.id !== optimistic.id) }); setDraft(text);
      setErr(e instanceof ApiError ? e.message : "Message failed. Please try again.");
    } finally { setBusy(false); }
  }
  async function outcome(stepId: string, o: "succeeded" | "failed") {
    if (!conv || busy) return;
    setBusy(true); setErr(null);
    try { apply(await api<SendResult>(`/conversations/${conv.id}/steps/${stepId}/outcome`, post({ outcome: o }))); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't save that."); } finally { setBusy(false); }
  }
  async function talkToHuman() {
    setBusy(true); setErr(null);
    try {
      const id = await ensureConversation();
      const e = await api<Escalation>("/escalations", post({ conversation_id: id }));
      await open(id); setConv(c => c && { ...c, escalation: e });
    } catch (x) { setErr(x instanceof ApiError ? x.message : "Couldn't reach support."); } finally { setBusy(false); }
  }

  const latestStep = [...(conv?.messages ?? [])].reverse().find(m => m.meta?.step)?.meta?.step?.step_id ?? null;
  const status = issue ? STATUS_LABEL[issue.status] ?? STATUS_LABEL.open : null;
  const humanActive = escalation && ["pending", "accepted", "callback"].includes(escalation.status);

  return (
    <div className="h-full flex">
      <section className="flex-1 min-w-0 flex flex-col" aria-label="Support chat">
        <header className="flex flex-wrap items-center gap-2.5 px-6 py-4 border-b border-outline">
          <div className="mr-auto min-w-0">
            <h1 className="text-2xl font-bold">Hi {user?.name.split(" ")[0]}, how can we help?</h1>
            <p className="text-sm text-on-surface-variant">Ask in your own words. I'll remember what you've already tried.</p>
          </div>
          <label className="sr-only" htmlFor="lang">Language</label>
          <select id="lang" value={lang} onChange={e => setLang(e.target.value)} className="h-11 rounded-sm bg-surface-high border border-outline-strong px-3 text-[15px] font-semibold">
            {LANGS.map(x => <option key={x.v} value={x.v}>{x.l}</option>)}
          </select>
          <Button variant="outline" onClick={async () => { if (!conv) { try { await ensureConversation(); } catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't start."); return; } } setVoiceMode(v => !v); }} aria-pressed={voiceMode}><Volume2 size={16} /> AI voice</Button>
          <Button onClick={talkToHuman} disabled={busy || !!humanActive}><PhoneCall size={16} /> Talk to a human</Button>
        </header>

        <div className="flex-1 overflow-y-auto p-6 flex flex-col gap-3">
          {loading ? <div className="grid place-items-center h-full"><Spinner /></div> :
            !conv || conv.messages.length === 0 ? (
              <EmptyState icon={<Sparkles size={32} />} title="Start a conversation" body="Describe your problem, or pick a common one. Answers come from Techsnap's help articles, with sources shown."
                action={<div className="flex flex-wrap gap-2 justify-center mt-2">{TOPICS.map(t => <button key={t} onClick={() => sendText(t)} className="rounded-sm bg-surface-high hover:bg-surface border border-outline-strong px-3 h-10 text-sm font-semibold transition-colors duration-base">{t}</button>)}</div>} />
            ) : conv.messages.map(m => <Bubble key={m.id} m={m} onOutcome={outcome} latestStepId={latestStep} busy={busy} />)}
          {busy && <div className="text-sm text-on-surface-variant flex items-center gap-2" role="status"><Spinner label="Thinking" /> {escalation?.status === "accepted" ? "Sending to your support agent…" : "Checking the help articles…"}</div>}

          {escalation && escalation.transport === "livekit" && (
            <Card className="p-4 border-primary/40">
              {escalation.status === "accepted" && escalation.call_id && !inCall && escalation.call_status !== "ended" && (<>
                <div className="font-bold">A support agent accepted your request</div>
                <p className="text-sm text-on-surface-variant mt-1 mb-3">They've read your conversation. Join now to talk with a real person.</p>
                <Button onClick={() => setInCall(true)}><PhoneCall size={16} /> Join call</Button>
              </>)}
              {escalation.status === "accepted" && inCall && escalation.call_id && <Suspense fallback={<Spinner />}><CallRoom callId={escalation.call_id} role="student" peerName="Support agent" onEnded={() => { setInCall(false); open(conv!.id); }} /></Suspense>}
            </Card>)}
          {escalation && <HumanSupport escalation={escalation} onChange={e => setConv(c => c && { ...c, escalation: e })} />}
          {voiceMode && conv && <Suspense fallback={<Spinner />}><VoicePanel conversationId={conv.id} lang={lang} onResult={apply} onClose={() => setVoiceMode(false)} /></Suspense>}
          <div ref={end} />
        </div>

        <footer className="p-4 border-t border-outline">
          {issue?.attempts.length ? <details className="md:hidden mb-2 rounded-sm bg-surface-low border border-outline px-3 py-2 text-sm"><summary className="font-bold cursor-pointer">What we've tried ({issue.attempts.length})</summary><div className="mt-2 flex flex-col gap-3"><IssuePanel issue={issue} status={status} /></div></details> : null}
          {err && <div className="mb-2"><ErrorNote>{err}</ErrorNote></div>}
          <form className="flex gap-2" onSubmit={e => { e.preventDefault(); sendText(draft); }}>
            <label className="sr-only" htmlFor="msg">Message</label>
            <input id="msg" value={draft} onChange={e => setDraft(e.target.value)} placeholder="Type your question…" maxLength={2000} autoComplete="off"
              className="flex-1 h-12 rounded-sm bg-surface-low border border-outline-strong px-4 text-base placeholder:text-on-surface-muted focus:border-primary outline-none transition-colors duration-base" />
            <VoiceButton lang={lang} disabled={busy} onTranscript={t => setDraft(d => (d ? d + " " : "") + t)} onError={setErr} />
            <Button type="submit" size="icon" disabled={busy || !draft.trim()} aria-label="Send"><Send size={18} /></Button>
          </form>
        </footer>
      </section>

      <aside className="hidden md:flex w-[300px] shrink-0 flex-col gap-3 bg-surface-low border-l border-outline p-4 overflow-y-auto" aria-label="Issue status">
        <IssuePanel issue={issue} status={status} />
      </aside>
    </div>
  );
}
