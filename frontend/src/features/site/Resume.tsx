import { Copy, Download } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { area, field, Page, SignInPrompt, SimNote } from "@/components/site/bits";
import { Button } from "@/components/ui/button";
import { Badge, Card, ErrorNote, Spinner } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { openAssistant } from "@/lib/assistantBus";
import { useAuth } from "@/lib/auth";
import { emit } from "@/lib/monitor";
import { post } from "@/lib/types";
import { usePageContext } from "@/lib/usePageContext";

interface Job { id: string; status: "queued" | "processing" | "done" | "failed"; result: { text: string; words: number; sections: string[] } | null; error: string | null }
interface Ats { score: number; matched: string[]; missing: string[]; sections: string[]; words: number; tips: string[]; method: string }
const lines = (s: string) => s.split("\n").map(x => x.trim()).filter(Boolean);
const REPORT_MS = 60000;

function Builder() {
  const [f, setF] = useState({ name: "", email: "", phone: "", location: "", summary: "", skills: "", experience: "", projects: "", education: "" });
  const [job, setJob] = useState<Job | null>(null); const [err, setErr] = useState<string | null>(null); const [busy, setBusy] = useState(false);
  const since = useRef(0); const reported = useRef(false);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF(p => ({ ...p, [k]: e.target.value }));
  useEffect(() => {
    if (!job || !["queued", "processing"].includes(job.status)) return;
    const t = window.setInterval(async () => {
      try {
        const j = await api<Job>(`/platform/resume/jobs/${job.id}`); setJob(j);
        const waited = Date.now() - since.current;
        if (["queued", "processing"].includes(j.status) && waited > REPORT_MS && !reported.current) { reported.current = true; emit("job_state", { job: "resume", id: job.id, state: j.status, wait_ms: waited }, "warning"); }
        if (j.status === "done" || j.status === "failed") emit("job_state", { job: "resume", id: job.id, state: j.status, wait_ms: waited });
      } catch { /* keep polling */ }
    }, 2000);
    return () => window.clearInterval(t);
  }, [job?.id, job?.status]);
  async function generate() {
    setBusy(true); setErr(null); since.current = Date.now(); reported.current = false;
    try { setJob(await api<Job>("/platform/resume/generate", post({ ...f, skills: f.skills.split(",").map(s => s.trim()).filter(Boolean), experience: lines(f.experience), projects: lines(f.projects), education: lines(f.education) }))); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't start generation."); } finally { setBusy(false); }
  }
  const text = job?.result?.text;
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card className="p-5 grid gap-3 content-start">
        <h2 className="text-xl font-bold">Your details</h2>
        {([["name", "Full name"], ["email", "Email"], ["phone", "Phone"], ["location", "Location"]] as const).map(([k, l]) => <label key={k} className="grid gap-1 text-sm font-semibold">{l}<input className={field} value={f[k]} onChange={set(k)} /></label>)}
        <label className="grid gap-1 text-sm font-semibold">Summary<textarea className={area} rows={3} value={f.summary} onChange={set("summary")} /></label>
        <label className="grid gap-1 text-sm font-semibold">Skills (comma separated)<input className={field} value={f.skills} onChange={set("skills")} placeholder="Python, React, SQL" /></label>
        <label className="grid gap-1 text-sm font-semibold">Experience (one per line)<textarea className={area} rows={3} value={f.experience} onChange={set("experience")} /></label>
        <label className="grid gap-1 text-sm font-semibold">Projects (one per line)<textarea className={area} rows={3} value={f.projects} onChange={set("projects")} /></label>
        <label className="grid gap-1 text-sm font-semibold">Education (one per line)<textarea className={area} rows={2} value={f.education} onChange={set("education")} /></label>
        <Button onClick={generate} disabled={busy || !f.name.trim() || job?.status === "processing" || job?.status === "queued"}>Generate resume</Button>
        {err && <ErrorNote>{err}</ErrorNote>}
      </Card>
      <Card className="p-5 grid gap-3 content-start min-h-[300px]" aria-live="polite">
        <h2 className="text-xl font-bold">Result</h2>
        {!job && <p className="text-on-surface-variant">Fill in your details and press Generate. Your resume appears here.</p>}
        {job && ["queued", "processing"].includes(job.status) && <div data-testid="resume-pending" className="flex items-center gap-3 text-on-surface-variant"><Spinner label="Generating" /> Generating your resume…
          <button className="ml-auto underline text-sm" onClick={() => openAssistant("My resume generation never completes")}>Taking too long?</button></div>}
        {job?.status === "failed" && <ErrorNote>{job.error ?? "Generation failed."}</ErrorNote>}
        {text && <>
          <pre data-testid="resume-text" className="whitespace-pre-wrap text-sm bg-surface-low border border-outline rounded-sm p-4 overflow-auto max-h-[480px]">{text}</pre>
          <div className="flex gap-2"><Button variant="outline" size="sm" onClick={() => navigator.clipboard?.writeText(text)}><Copy size={14} /> Copy</Button>
            <Button variant="outline" size="sm" onClick={() => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([text], { type: "text/plain" })); a.download = "resume.txt"; a.click(); }}><Download size={14} /> Download .txt</Button></div></>}
      </Card>
    </div>
  );
}

function AtsChecker() {
  const [resume, setResume] = useState(""); const [jd, setJd] = useState(""); const [res, setRes] = useState<Ats | null>(null); const [err, setErr] = useState<string | null>(null); const [busy, setBusy] = useState(false);
  async function check() {
    setBusy(true); setErr(null);
    try { setRes(await api<Ats>("/platform/resume/ats", post({ resume_text: resume, job_description: jd }))); } catch (e) { setErr(e instanceof ApiError ? e.message : "Check failed."); } finally { setBusy(false); }
  }
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card className="p-5 grid gap-3 content-start">
        <label className="grid gap-1 text-sm font-semibold">Your resume (paste text)<textarea className={area + " min-h-[200px]"} value={resume} onChange={e => setResume(e.target.value)} /></label>
        <label className="grid gap-1 text-sm font-semibold">Job description<textarea className={area + " min-h-[160px]"} value={jd} onChange={e => setJd(e.target.value)} /></label>
        <Button onClick={check} disabled={busy || resume.trim().length < 20 || jd.trim().length < 20}>{busy ? "Checking…" : "Check ATS score"}</Button>
        {err && <ErrorNote>{err}</ErrorNote>}
      </Card>
      <Card className="p-5 grid gap-3 content-start" aria-live="polite">
        <h2 className="text-xl font-bold">Result</h2>
        {!res ? <p className="text-on-surface-variant">Paste your resume and a job description to see keyword coverage and tips.</p> : <>
          <div className="text-5xl font-extrabold text-primary" data-testid="ats-score">{res.score}<span className="text-xl text-on-surface-variant">/100</span></div>
          <div><div className="font-bold mb-1">Matched keywords</div><div className="flex flex-wrap gap-1.5">{res.matched.length ? res.matched.map(m => <Badge key={m} tone="success">{m}</Badge>) : <span className="text-on-surface-variant">None</span>}</div></div>
          <div><div className="font-bold mb-1">Missing keywords</div><div className="flex flex-wrap gap-1.5">{res.missing.length ? res.missing.map(m => <Badge key={m} tone="warning">{m}</Badge>) : <span className="text-on-surface-variant">None</span>}</div></div>
          {!!res.tips.length && <ul className="list-disc pl-5 text-on-surface-variant">{res.tips.map(t => <li key={t}>{t}</li>)}</ul>}
          <SimNote>{res.method}</SimNote></>}
      </Card>
    </div>
  );
}

export function Resume() {
  const { user } = useAuth();
  usePageContext("resume");
  const [tab, setTab] = useState<"build" | "ats">("build");
  if (!user) return <Page title="Resume builder & ATS checker"><SignInPrompt what="build a resume" /></Page>;
  return (
    <Page title="Resume builder & ATS checker" intro="Generate a clean text resume, then check how well it matches a job description.">
      <div role="tablist" className="flex gap-2 mb-6">{([["build", "Resume builder"], ["ats", "ATS checker"]] as const).map(([k, l]) =>
        <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={"h-11 px-5 rounded-sm font-bold border " + (tab === k ? "bg-secondary border-primary" : "bg-surface-high border-outline-strong hover:bg-surface")}>{l}</button>)}</div>
      {tab === "build" ? <Builder /> : <AtsChecker />}
    </Page>
  );
}
