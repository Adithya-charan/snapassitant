import { CheckCircle2, XCircle } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Loading, LoadError, Page, SignInPrompt } from "@/components/site/bits";
import { Button } from "@/components/ui/button";
import { Badge, Card, ErrorNote } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { openAssistant } from "@/lib/assistantBus";
import { useAuth } from "@/lib/auth";
import { emit } from "@/lib/monitor";
import { post, type Attempt2 } from "@/lib/types";
import { usePageContext } from "@/lib/usePageContext";

const PENDING_REPORT_MS = 45000;

export function MockTestRun() {
  const { code = "" } = useParams();
  const { user } = useAuth();
  usePageContext("mock-test", code);
  const [a, setA] = useState<Attempt2 | null>(null); const [err, setErr] = useState<ApiError | null>(null); const [loading, setLoading] = useState(true);
  const [answers, setAnswers] = useState<Record<string, number>>({}); const [cur, setCur] = useState(0); const [busy, setBusy] = useState(false); const [msg, setMsg] = useState<string | null>(null);
  const [left, setLeft] = useState<number | null>(null);
  const saveTimer = useRef<number | undefined>(undefined);
  const pendingSince = useRef<number | null>(null); const reported = useRef(false);

  const start = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    try { const r = await api<Attempt2>(`/platform/tests/${code}/start`, post()); setA(r); setAnswers(r.answers ?? {}); setErr(null); }
    catch (e) { setErr(e instanceof ApiError ? e : new ApiError(0, "Couldn't start the test.")); } finally { setLoading(false); }
  }, [code, user]);
  useEffect(() => { void start(); }, [start]);

  // countdown (display only; submission is always the student's own action)
  useEffect(() => {
    if (!a || a.status !== "in_progress") return;
    const end = new Date(a.started_at).getTime() + a.minutes * 60000;
    const tick = () => setLeft(Math.max(0, Math.round((end - Date.now()) / 1000)));
    tick(); const t = window.setInterval(tick, 1000); return () => window.clearInterval(t);
  }, [a?.id, a?.status]);

  // poll while grading; report "submission pending" only if it persists
  useEffect(() => {
    if (!a || a.status !== "submitting") return;
    if (pendingSince.current === null) { pendingSince.current = Date.now(); reported.current = false; emit("submission_state", { test: code, attempt: a.id, state: "pending", wait_ms: 0 }); }
    const t = window.setInterval(async () => {
      try {
        const r = await api<Attempt2>(`/platform/attempts/${a.id}`);
        setA(r);
        const waited = Date.now() - (pendingSince.current ?? Date.now());
        if (r.status === "submitting" && waited > PENDING_REPORT_MS && !reported.current) { reported.current = true; emit("submission_state", { test: code, attempt: a.id, state: "pending", wait_ms: waited }, "warning"); }
        if (r.status !== "submitting") { emit("submission_state", { test: code, attempt: a.id, state: r.status === "submitted" ? "submitted" : "failed", wait_ms: waited }); pendingSince.current = null; }
      } catch { /* keep polling; the failed request is reported by the API layer */ }
    }, 2500);
    return () => window.clearInterval(t);
  }, [a?.id, a?.status, code]);

  const choose = (qi: number, oi: number) => {
    const next = { ...answers, [String(qi)]: oi }; setAnswers(next); setMsg(null);
    window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(async () => { try { await api(`/platform/attempts/${a!.id}/answers`, { method: "PUT", body: JSON.stringify({ answers: next }) }); setMsg("Saved"); } catch (e) { setMsg(e instanceof ApiError ? e.message : "Couldn't save your answer"); } }, 500);
  };
  const submit = async () => {
    if (!a) return; setBusy(true); setMsg(null);
    try {
      window.clearTimeout(saveTimer.current);
      await api(`/platform/attempts/${a.id}/answers`, { method: "PUT", body: JSON.stringify({ answers }) });
      setA(await api<Attempt2>(`/platform/attempts/${a.id}/submit`, post()));
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "Submit failed. Your answers are saved: try again."); } finally { setBusy(false); }
  };

  if (!user) return <Page title="Mock test"><SignInPrompt what="take this test" /></Page>;
  if (loading) return <Page title="Mock test"><Loading label="Loading test" /></Page>;
  if (err || !a) return <Page title="Mock test"><LoadError error={err!} onRetry={start} what="this test" /></Page>;

  if (a.status === "submitted") {
    return (
      <Page title={`${a.title}: results`} actions={<Link to="/mock-tests"><Button variant="outline">All tests</Button></Link>}>
        <Card className="p-6 grid gap-4" data-testid="test-result">
          <div className="text-5xl font-extrabold text-primary">{a.score}<span className="text-2xl text-on-surface-variant"> / {a.total}</span></div>
          <ol className="grid gap-3">{a.questions.map((q, i) => {
            const r = a.review?.[i]; const ok = r && r.yours === r.correct;
            return <li key={i} className="grid gap-1"><div className="flex items-start gap-2">{ok ? <CheckCircle2 size={18} className="text-success mt-0.5" /> : <XCircle size={18} className="text-danger mt-0.5" />}<span className="font-semibold">{q.q}</span></div>
              <div className="pl-7 text-sm text-on-surface-variant">Correct: {q.options[r?.correct ?? 0]}{!ok && <> · You chose: {r?.yours === undefined ? "no answer" : q.options[r.yours]}</>}</div></li>;
          })}</ol>
        </Card>
      </Page>);
  }
  if (a.status === "submitting" || a.status === "failed") {
    return (
      <Page title={a.title}>
        <Card className="p-8 grid gap-3 place-items-center text-center" data-testid="grading" role="status">
          {a.status === "submitting" ? <><Loading label="Grading your answers" /><p className="text-on-surface-variant">Your answers are saved and submitted. This normally takes a few seconds.</p>
            <Button variant="outline" size="sm" onClick={() => openAssistant("My test submission is stuck on grading")}>It's taking too long: ask ResolveIQ</Button></>
            : <><ErrorNote>Grading failed. Your answers are still saved.</ErrorNote><Button onClick={() => openAssistant("My test submission failed")}>Ask ResolveIQ</Button></>}
        </Card>
      </Page>);
  }
  const q = a.questions[cur];
  const mm = left === null ? "" : `${String(Math.floor(left / 60)).padStart(2, "0")}:${String(left % 60).padStart(2, "0")}`;
  return (
    <Page title={a.title} actions={<Badge tone={left !== null && left < 60 ? "warning" : "neutral"}>Time left {mm}</Badge>}>
      <div className="grid gap-6 lg:grid-cols-[1fr_260px]">
        <Card className="p-5 grid gap-4 content-start">
          <div className="text-sm text-on-surface-variant">Question {cur + 1} of {a.questions.length}</div>
          <h2 className="text-xl font-bold">{q.q}</h2>
          <div role="radiogroup" aria-label="Options" className="grid gap-2">{q.options.map((o, oi) => (
            <label key={oi} className={"flex items-center gap-3 rounded-sm border px-4 h-12 cursor-pointer transition-colors " + (answers[String(cur)] === oi ? "border-primary bg-secondary/60" : "border-outline-strong hover:bg-surface-high")}>
              <input type="radio" name={`q${cur}`} checked={answers[String(cur)] === oi} onChange={() => choose(cur, oi)} className="accent-[#EE11BD]" /> {o}</label>))}</div>
          <div className="flex gap-2"><Button variant="outline" disabled={cur === 0} onClick={() => setCur(cur - 1)}>Previous</Button><Button variant="outline" disabled={cur === a.questions.length - 1} onClick={() => setCur(cur + 1)}>Next</Button></div>
        </Card>
        <aside className="grid gap-3 content-start">
          <Card className="p-4 grid gap-3"><div className="font-bold">Questions</div>
            <div className="flex flex-wrap gap-2">{a.questions.map((_, i) => <button key={i} onClick={() => setCur(i)} aria-label={`Question ${i + 1}${answers[String(i)] !== undefined ? ", answered" : ""}`} aria-current={i === cur}
              className={"h-9 w-9 rounded-sm text-sm font-bold border " + (i === cur ? "border-primary " : "border-outline-strong ") + (answers[String(i)] !== undefined ? "bg-secondary" : "bg-surface-high")}>{i + 1}</button>)}</div>
            <div className="text-sm text-on-surface-variant">{Object.keys(answers).length} of {a.questions.length} answered{msg ? ` · ${msg}` : ""}</div>
            <Button onClick={submit} disabled={busy}>{busy ? "Submitting…" : "Submit test"}</Button>
            <p className="text-xs text-on-surface-muted">Only you can submit. Nothing is ever submitted automatically.</p></Card>
        </aside>
      </div>
    </Page>
  );
}
