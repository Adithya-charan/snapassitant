import { AlertTriangle, Bot, CheckCircle2, Cpu, Eye, FlaskConical, Radio } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Badge, Card, EmptyState, ErrorNote, Spinner } from "@/components/ui/primitives";
import { apiBlob } from "@/lib/api";
import { cn } from "@/lib/cn";
import { usePoll } from "@/lib/hooks";
import type { EvidenceItem, IncidentFull, IncidentRow } from "@/lib/types";

const TONE: Record<string, "neutral" | "warning" | "success" | "primary" | "danger"> = { detected: "warning", investigating: "warning", awaiting_approval: "warning", awaiting_verification: "warning", verified_resolved: "success", escalated: "primary", dismissed: "neutral", unresolved: "danger" };
const HYP_TONE = { confirmed: "success", probable: "warning", unverified: "neutral", rejected: "neutral" } as const;
const label = (s: string) => s.replace(/_/g, " ");

export function Screenshot({ id }: { id: string }) {
  const [url, setUrl] = useState<string | null>(null); const [err, setErr] = useState(false);
  useEffect(() => { let u: string | null = null; apiBlob(`/incidents/${id}/screenshot`).then(b => { u = URL.createObjectURL(b); setUrl(u); }).catch(() => setErr(true)); return () => { if (u) URL.revokeObjectURL(u); }; }, [id]);
  if (err) return <div className="text-sm text-on-surface-muted">Screenshot unavailable.</div>;
  return url ? <img src={url} alt="Page as the Browser Agent saw it" className="rounded-sm border border-outline-strong max-h-[320px]" /> : <Spinner />;
}

function EvidenceRow({ e }: { e: EvidenceItem }) {
  const t = e.type ?? e.kind ?? "event";
  return (
    <li className="rounded-sm bg-surface-low border border-outline px-3 py-2 text-sm grid gap-1">
      <div className="flex flex-wrap items-center gap-2"><Badge tone={t === "browser" ? "primary" : t === "check" ? "success" : "neutral"}>{e.phase === "verification" ? "verification check" : t}</Badge>
        {e.name && <span className="font-semibold">{label(e.name)}</span>}{e.status && <span className="text-on-surface-variant">{e.status}</span>}{e.simulated && <Badge tone="warning">simulated data</Badge>}<span className="ml-auto text-xs text-on-surface-muted">{e.at ? new Date(e.at).toLocaleTimeString() : ""}</span></div>
      {e.summary && <div className="text-on-surface-variant">{e.summary}</div>}
      {e.facts && Object.keys(e.facts).length > 0 && <div className="text-on-surface-variant font-mono text-xs break-words">{Object.entries(e.facts).slice(0, 8).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join("  ")}</div>}
      {e.type === "browser" && <div className="text-xs text-on-surface-variant">{e.failed_requests?.length ? `Failed requests: ${e.failed_requests.map(f => `${f.status} ${f.url}`).join(", ")}. ` : ""}{e.console_errors?.length ? `Console: ${e.console_errors.join(" | ")}` : ""}</div>}
      {e.trace_id && <div className="text-xs text-on-surface-muted">trace {e.trace_id.slice(0, 12)}…</div>}
    </li>
  );
}

export function IncidentDetail({ id }: { id: string }) {
  const { data: inc, error } = usePoll<IncidentFull>(`/incidents/${id}/full`, 4000);
  if (error && !inc) return <ErrorNote>{error}</ErrorNote>;
  if (!inc) return <Spinner />;
  const res = inc.resolution;
  return (
    <Card className="p-5 grid gap-5" data-testid="incident-detail">
      <div className="flex flex-wrap items-start gap-2">
        <div className="mr-auto"><h2 className="text-xl font-bold">{inc.title}</h2><div className="text-sm text-on-surface-variant">{inc.student?.name ?? "—"}{inc.student?.ref ? ` · ${inc.student.ref}` : ""} · {inc.page ?? "no page"} · seen {inc.occurrences}×</div></div>
        <Badge tone={TONE[inc.status] ?? "neutral"}>{label(inc.status)}</Badge>
        {inc.mode === "developer" ? <Badge tone="warning"><FlaskConical size={13} /> SIMULATED · Developer Mode</Badge> : <Badge tone="success"><Radio size={13} /> Production</Badge>}
      </div>
      <div className="flex flex-wrap gap-2 text-sm"><Badge>Confidence: {inc.confidence ?? "unresolved"}</Badge><Badge>Scope: {label(inc.scope ?? "unknown")}</Badge><Badge>Severity: {inc.severity}</Badge>{inc.scenario && <Badge>Scenario: {inc.scenario}</Badge>}</div>

      {res?.handover?.summary && <div className="rounded-sm bg-secondary/40 border border-secondary p-4"><div className="text-sm font-bold mb-1">Handover summary</div><p className="text-[15px] text-on-surface-variant">{res.handover.summary}</p>
        {!!res.handover.findings?.length && <ul className="mt-2 grid gap-1 text-sm">{res.handover.findings.map((f, i) => <li key={i}><Badge tone={f.label === "VERIFIED" ? "success" : f.label === "INFERRED" ? "warning" : "neutral"}>{f.label}</Badge> <span className="text-on-surface-variant">{f.text}</span></li>)}</ul>}</div>}

      <section><h3 className="font-bold mb-2 flex items-center gap-2"><Cpu size={16} /> Diagnosis</h3>
        {inc.hypotheses.length === 0 ? <div className="text-sm text-on-surface-variant">Not diagnosed yet.</div> : <ul className="grid gap-2">{inc.hypotheses.map(h => (
          <li key={h.id} className={cn("rounded-sm border px-3 py-2 text-sm", h.status === "rejected" ? "border-outline opacity-60" : "border-outline-strong")}>
            <div className="flex flex-wrap items-center gap-2"><Badge tone={HYP_TONE[h.status]}>{h.status}</Badge><span className="font-semibold">{h.label}</span>{h.source === "llm" && <Badge tone="warning"><Bot size={12} /> model suggestion: unverified</Badge>}</div>
            {!!h.because.length && <ul className="list-disc pl-5 text-on-surface-variant mt-1">{h.because.map((b, i) => <li key={i}>{b}</li>)}</ul>}</li>))}</ul>}</section>

      {(inc.actions.length > 0 || inc.attempts.length > 0) && <section><h3 className="font-bold mb-2">Recovery</h3>
        <ul className="grid gap-2 text-sm">{inc.actions.map(a => <li key={a.id} className="rounded-sm border border-outline px-3 py-2"><div className="flex flex-wrap gap-2 items-center"><span className="font-semibold">{a.label}</span><Badge>{a.tool}</Badge><Badge tone={a.status === "ok" ? "success" : "warning"}>{a.status}</Badge>{a.verdict && <Badge tone={a.verdict === "verified" ? "success" : a.verdict === "failed" ? "danger" : "warning"}>verification: {a.verdict}</Badge>}</div><div className="text-on-surface-variant">{a.reason}</div></li>)}
          {inc.attempts.map((a, i) => <li key={i} className="text-on-surface-variant">Attempt {i + 1}: {a.label} → <b>{a.verdict}</b> ({a.reasons.join("; ")})</li>)}</ul></section>}
      {res?.verification_reasons && <div className="text-sm text-on-surface-variant flex gap-2"><CheckCircle2 size={16} className="text-success mt-0.5" />Independent verification: {res.verdict}. {res.verification_reasons.join("; ")}</div>}

      <section><h3 className="font-bold mb-2 flex items-center gap-2"><Eye size={16} /> Evidence timeline</h3>
        {inc.has_screenshot && <div className="mb-3"><div className="text-xs text-on-surface-muted mb-1">Browser Agent screenshot (student consented)</div><Screenshot id={inc.id} /></div>}
        <ul className="grid gap-2">{inc.evidence.map((e, i) => <EvidenceRow key={i} e={e} />)}</ul></section>

      <details><summary className="cursor-pointer font-bold">Agent trace ({inc.agent_trace.reduce((n, r) => n + r.messages.length, 0)} typed messages)</summary>
        <div className="grid gap-3 mt-2">{inc.agent_trace.map(r => <div key={r.run} className="rounded-sm border border-outline p-3"><div className="text-sm font-semibold mb-1">{r.phase} · {r.status}</div>
          <ol className="grid gap-1 text-xs font-mono">{r.messages.map(m => <li key={m.seq} className="break-words"><span className="text-primary">{m.from}→{m.to}</span> <b>{m.type}</b> <span className="text-on-surface-variant">{JSON.stringify(m.payload).slice(0, 220)}</span></li>)}</ol></div>)}</div></details>
      <details><summary className="cursor-pointer font-bold">Tool audit ({inc.tool_audit.length})</summary>
        <ul className="grid gap-1 mt-2 text-sm">{inc.tool_audit.map((a, i) => <li key={i} className="flex flex-wrap gap-2 items-center"><span className="font-mono">{a.tool}</span><Badge>{a.permission.replace("_", " ")}</Badge><Badge tone={a.status === "ok" ? "success" : "warning"}>{a.status}</Badge><span className="text-on-surface-muted">{a.actor} · {a.ms} ms</span></li>)}</ul></details>
    </Card>
  );
}

export function IncidentsPage() {
  const [params, setParams] = useSearchParams();
  const [mode, setMode] = useState<"" | "production" | "developer">(params.get("id") ? "" : "production");   // a link to one incident must not hide it behind the Production filter
  const [status, setStatus] = useState("");
  const q = new URLSearchParams({ ...(mode && { mode }), ...(status && { status }) }).toString();
  const { data, error, loading } = usePoll<{ items: IncidentRow[] }>(`/incidents${q ? "?" + q : ""}`, 5000);
  const sel = params.get("id");
  return (
    <div className="h-full overflow-y-auto p-4 md:p-6">
      <div className="flex flex-wrap items-center gap-3 mb-4"><h1 className="text-2xl font-bold mr-auto">Detected incidents</h1>
        <div className="flex gap-1">{([["production", "Production"], ["developer", "Developer (simulated)"], ["", "All"]] as const).map(([v, l]) => <button key={l} aria-pressed={mode === v} onClick={() => setMode(v)} className={cn("h-9 px-3 rounded-sm text-sm font-semibold border", mode === v ? "bg-secondary border-primary" : "bg-surface-high border-outline-strong")}>{l}</button>)}</div>
        <select value={status} onChange={e => setStatus(e.target.value)} aria-label="Status" className="h-9 rounded-sm bg-surface-high border border-outline-strong px-2 text-sm"><option value="">Any status</option>{Object.keys(TONE).map(s => <option key={s} value={s}>{label(s)}</option>)}</select></div>
      <div className="grid gap-4 lg:grid-cols-[360px_1fr]">
        <div className="grid gap-2 content-start">
          {loading && !data ? <Spinner /> : error && !data ? <ErrorNote>{error}</ErrorNote> : data!.items.length === 0 ? <Card><EmptyState icon={<AlertTriangle size={28} />} title="Nothing detected" body={mode === "production" ? "No real student problems detected. That's what a healthy platform looks like. Production mode never creates test failures." : "No incidents for this filter."} /></Card> :
            data!.items.map(i => <button key={i.id} onClick={() => setParams({ id: i.id })} className={cn("text-left rounded-md border p-3 grid gap-1 transition-colors", sel === i.id ? "border-primary bg-secondary/30" : "border-outline bg-surface hover:bg-surface-high")}>
              <div className="flex gap-2 items-center"><Badge tone={TONE[i.status] ?? "neutral"}>{label(i.status)}</Badge>{i.mode === "developer" && <Badge tone="warning">SIMULATED</Badge>}<span className="ml-auto text-xs text-on-surface-muted">{new Date(i.updated_at).toLocaleTimeString()}</span></div>
              <div className="font-semibold">{i.title}</div><div className="text-xs text-on-surface-variant">{i.student_name ?? "—"} · {i.occurrences}× · {i.confidence ?? "unresolved"}</div></button>)}
        </div>
        <div>{sel ? <IncidentDetail id={sel} /> : <Card><EmptyState title="Select an incident" body="See what was detected, the evidence, the diagnosis with confidence levels, the recovery attempted and how it was verified." /></Card>}</div>
      </div>
      {error && data && <div className="mt-3"><ErrorNote>{error}</ErrorNote></div>}
    </div>
  );
}
