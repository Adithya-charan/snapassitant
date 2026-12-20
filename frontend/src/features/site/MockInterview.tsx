import { Mic, MicOff } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { trackAi } from "./aiTrack";
import { area, Loading, LoadError, Page, SignInPrompt } from "@/components/site/bits";
import { VoiceButton } from "@/features/student/VoiceButton";
import { Button } from "@/components/ui/button";
import { Badge, Card, ErrorNote } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { emit } from "@/lib/monitor";
import type { ModelInfo } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { usePageContext } from "@/lib/usePageContext";

interface Topic { topic: string; questions: { index: number; q: string }[] }
interface Feedback { question: string; score: number; strengths: string[]; improvements: string[]; key_points: string[]; source: "ai" | "rubric"; model: ModelInfo | null }

export function MockInterview() {
  const { user } = useAuth();
  usePageContext("mock-interview");
  const [params] = useSearchParams();
  const { data, error, loading, reload } = useApi<{ items: Topic[] }>("/platform/interview/topics");
  const [topic, setTopic] = useState(params.get("topic") ?? "javascript");
  const [qi, setQi] = useState(Number(params.get("q") ?? 0) || 0);
  const [answer, setAnswer] = useState(""); const [busy, setBusy] = useState(false);
  const [fb, setFb] = useState<Feedback | null>(null); const [err, setErr] = useState<string | null>(null);
  const [mic, setMic] = useState<"unknown" | "ok" | "blocked">("unknown");
  if (!user) return <Page title="AI mock interview"><SignInPrompt what="practise a mock interview" /></Page>;
  if (loading) return <Page title="AI mock interview"><Loading /></Page>;
  if (error || !data) return <Page title="AI mock interview"><LoadError error={error!} onRetry={reload} what="interview topics" /></Page>;
  const t = data.items.find(x => x.topic === topic) ?? data.items[0];
  const q = t.questions[Math.min(qi, t.questions.length - 1)];

  async function checkMic() {
    try { const s = await navigator.mediaDevices.getUserMedia({ audio: true }); s.getTracks().forEach(x => x.stop()); setMic("ok"); emit("mic_ok"); }
    catch (e) { setMic("blocked"); emit("mic_error", { name: (e as { name?: string })?.name ?? "Error" }, "warning"); }
  }
  async function submit() {
    setBusy(true); setErr(null); setFb(null);
    try { setFb(await trackAi("mock-interview", () => api<Feedback>("/platform/interview/evaluate", { method: "POST", body: JSON.stringify({ topic: t.topic, index: q.index, answer }) }, { timeoutMs: 120000 }))); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't evaluate your answer."); } finally { setBusy(false); }
  }
  return (
    <Page title="AI mock interview" intro="Answer the way you would in a real interview. Type, or dictate with your microphone, then get scored feedback against the key points.">
      <div className="grid gap-6 lg:grid-cols-[300px_1fr]">
        <div className="grid gap-4 content-start">
          <Card className="p-4 grid gap-2"><h2 className="font-bold">Topic</h2>
            <div className="flex flex-wrap gap-2">{data.items.map(x => <button key={x.topic} onClick={() => { setTopic(x.topic); setQi(0); setFb(null); setAnswer(""); }} aria-pressed={x.topic === t.topic}
              className={"rounded-sm px-3 h-9 text-sm font-semibold border " + (x.topic === t.topic ? "bg-secondary border-primary" : "bg-surface-high border-outline-strong hover:bg-surface")}>{x.topic}</button>)}</div></Card>
          <Card className="p-4 grid gap-2"><h2 className="font-bold">Microphone check</h2>
            <p className="text-sm text-on-surface-variant">Optional. Voice input needs browser permission.</p>
            <Button variant="outline" onClick={checkMic}>{mic === "blocked" ? <MicOff size={16} /> : <Mic size={16} />} Test microphone</Button>
            {mic === "ok" && <Badge tone="success">Microphone works</Badge>}
            {mic === "blocked" && <div role="alert" data-testid="mic-blocked" className="text-sm text-danger">The microphone is blocked. Allow it in your browser's address bar, or type your answers instead.</div>}</Card>
        </div>
        <Card className="p-5 grid gap-4">
          <div className="flex items-center gap-2"><Badge tone="primary">Question {q.index + 1} of {t.questions.length}</Badge></div>
          <h2 className="text-xl md:text-2xl font-bold">{q.q}</h2>
          <label className="grid gap-1 text-sm font-semibold">Your answer<textarea className={area + " min-h-[160px]"} value={answer} onChange={e => setAnswer(e.target.value)} maxLength={4000} placeholder="Type your answer…" /></label>
          <div className="flex flex-wrap items-center gap-2">
            <VoiceButton lang="en" disabled={busy} onTranscript={x => setAnswer(a => (a ? a + " " : "") + x)} onError={setErr} />
            <Button onClick={submit} disabled={busy || answer.trim().length < 3}>{busy ? "Evaluating…" : "Get feedback"}</Button>
            <Button variant="ghost" onClick={() => { setQi((qi + 1) % t.questions.length); setFb(null); setAnswer(""); setErr(null); }}>Next question</Button>
          </div>
          {err && <ErrorNote>{err}</ErrorNote>}
          {fb && (
            <div className="grid gap-3 border-t border-outline pt-4" data-testid="interview-feedback" aria-live="polite">
              <div className="flex items-center gap-3"><span className="text-4xl font-extrabold text-primary">{fb.score}<span className="text-lg text-on-surface-variant">/10</span></span>
                <Badge tone={fb.source === "ai" ? "primary" : "warning"}>{fb.source === "ai" ? `AI feedback · ${fb.model?.model}` : "Keyword-rubric fallback: the AI model was unavailable"}</Badge></div>
              {!!fb.strengths.length && <div><div className="font-bold">What you covered</div><ul className="list-disc pl-5 text-on-surface-variant">{fb.strengths.map(s => <li key={s}>{s}</li>)}</ul></div>}
              {!!fb.improvements.length && <div><div className="font-bold">To improve</div><ul className="list-disc pl-5 text-on-surface-variant">{fb.improvements.map(s => <li key={s}>{s}</li>)}</ul></div>}
              <details className="text-sm text-on-surface-variant"><summary className="cursor-pointer font-semibold">Key points an interviewer expects</summary><ul className="list-disc pl-5 mt-1">{fb.key_points.map(s => <li key={s}>{s}</li>)}</ul></details>
            </div>)}
        </Card>
      </div>
    </Page>
  );
}
