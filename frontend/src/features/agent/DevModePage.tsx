import { FlaskConical, Play, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Badge, Card, EmptyState, ErrorNote, Spinner } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { post, type EvalResult, type ScenarioInfo, type ScenarioReport } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const pct = (n: number | null | undefined) => (n === null || n === undefined ? "n/a" : `${Math.round(n * 100)}%`);

export function DevModePage() {
  const { user } = useAuth();
  const { data: st } = useApi<{ enabled: boolean; label: string }>("/dev/status");
  const enabled = !!st?.enabled && user?.role === "admin";
  const { data: sc, error } = useApi<{ items: ScenarioInfo[] }>(enabled ? "/dev/scenarios" : null, [enabled]);
  const [reports, setReports] = useState<Record<string, ScenarioReport>>({}); const [busy, setBusy] = useState<string | null>(null); const [err, setErr] = useState<string | null>(null);
  const [evalRes, setEvalRes] = useState<EvalResult | null>(null); const [msg, setMsg] = useState<string | null>(null);
  const run = async (id: string) => {
    setBusy(id); setErr(null);
    try { const r = await api<ScenarioReport>(`/dev/scenarios/${id}/run`, post(), { timeoutMs: 180000 }); setReports(p => ({ ...p, [id]: r })); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Scenario failed to run."); } finally { setBusy(null); }
  };
  const all = async () => {
    setBusy("*"); setErr(null);
    try { const r = await api<EvalResult>("/dev/evaluate", post(), { timeoutMs: 590000 }); setEvalRes(r); setReports(Object.fromEntries(r.reports.map(x => [x.scenario, x]))); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Evaluation failed."); } finally { setBusy(null); }
  };
  const clean = async () => { setBusy("clean"); try { const r = await api<{ deleted_fixture_users: number }>("/dev/fixtures", { method: "DELETE" }); setMsg(`Removed ${r.deleted_fixture_users} fixture user(s).`); } catch (e) { setErr(e instanceof ApiError ? e.message : "Cleanup failed."); } finally { setBusy(null); } };

  return (
    <div className="h-full overflow-y-auto p-4 md:p-6 grid gap-5 content-start">
      <div className="flex flex-wrap items-center gap-3"><h1 className="text-2xl font-bold mr-auto flex items-center gap-2"><FlaskConical className="text-warning" /> Developer Mode</h1>
        <Badge tone="warning">SIMULATED: testing only</Badge></div>
      <Card className="p-4 text-sm text-on-surface-variant">Developer Mode runs <strong className="text-on-surface">controlled scenarios on throw-away fixture students</strong> through the same detection, diagnosis, recovery and verification code that production uses. Results never appear in the Production incident list and never touch real students. Each run states what <em>should</em> happen, then compares it with what the system <em>actually</em> did, using a ground-truth check that does not rely on the verifier.</Card>
      {st && !st.enabled && <Card><EmptyState icon={<FlaskConical size={28} />} title="Developer Mode is switched off" body="Set DEVELOPER_MODE=true in the backend environment and sign in as an admin. It is off by default so a production deployment can never create test incidents." /></Card>}
      {st?.enabled && user?.role !== "admin" && <ErrorNote>Developer Mode is admin-only.</ErrorNote>}
      {enabled && (<>
        <div className="flex flex-wrap gap-2"><Button onClick={all} disabled={!!busy}>{busy === "*" ? <><Spinner label="Running" /> Running every scenario…</> : <><Play size={16} /> Run all &amp; measure</>}</Button>
          <Button variant="outline" onClick={clean} disabled={!!busy}><Trash2 size={16} /> Delete fixture users</Button><Link to="/agent/incidents"><Button variant="ghost">View incidents</Button></Link></div>
        {msg && <div className="text-sm text-success">{msg}</div>}{err && <ErrorNote>{err}</ErrorNote>}
        {evalRes && <Card className="p-5 grid gap-3" data-testid="dev-metrics"><div className="flex items-center gap-2"><h2 className="text-lg font-bold mr-auto">Measured results</h2><Badge tone="warning">{evalRes.label}</Badge></div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">{[["Scenarios passed", `${evalRes.metrics.passed}/${evalRes.metrics.scenarios}`], ["Detection recall", pct(evalRes.metrics.detection_recall)], ["False alerts on normal activity", String(evalRes.metrics.false_alerts_on_normal_activity)], ["Diagnosis accuracy", pct(evalRes.metrics.diagnosis_accuracy)], ["Outcome accuracy", pct(evalRes.metrics.outcome_accuracy)], ["Escalation accuracy", pct(evalRes.metrics.escalation_accuracy)], ["False recovery rate", pct(evalRes.metrics.false_recovery_rate)], ["Avg investigate", evalRes.metrics.avg_ms.investigate ? `${evalRes.metrics.avg_ms.investigate} ms` : "n/a"]].map(([l, v]) => <div key={l} className="rounded-sm bg-surface-low border border-outline p-3"><div className="text-2xl font-extrabold">{v}</div><div className="text-on-surface-variant">{l}</div></div>)}</div>
          <p className="text-xs text-on-surface-muted">Small, hand-written scenario set: these numbers describe this test suite, not real-world accuracy.</p></Card>}
        {error && <ErrorNote>{error.message}</ErrorNote>}
        <div className="grid gap-3">{sc?.items.map(s => { const r = reports[s.id]; return (
          <Card key={s.id} className="p-4 grid gap-2" data-testid={`scenario-${s.id}`}>
            <div className="flex flex-wrap items-center gap-2"><h3 className="font-bold mr-auto">{s.title}</h3>{s.negative_control && <Badge>negative control: must raise nothing</Badge>}
              {r && <Badge tone={r.passed ? "success" : "danger"}>{r.passed ? "PASSED" : "FAILED"}</Badge>}
              <Button size="sm" variant="outline" disabled={!!busy} onClick={() => run(s.id)}>{busy === s.id ? "Running…" : "Run"}</Button></div>
            <p className="text-sm text-on-surface-variant">{s.description}</p>
            <div className="text-xs text-on-surface-muted">Expected → kind: {s.expect.kind ?? "none"} · root cause: {s.expect.root_cause ?? "n/a"} · outcome: {s.expect.outcome ?? "no incident"}</div>
            {r && <div className="rounded-sm bg-surface-low border border-outline p-3 text-sm grid gap-1">
              {r.error ? <ErrorNote>{r.error}</ErrorNote> : <><div>Actual → detected: {r.detected_kinds?.join(", ") || "nothing"} · root cause: {r.root_cause ?? "n/a"} ({r.confidence ?? "n/a"}) · final: {r.final_status ?? "n/a"}</div>
                <div className="flex flex-wrap gap-1.5">{Object.entries(r.checks ?? {}).map(([k, v]) => <Badge key={k} tone={v ? "success" : "danger"}>{k.replace(/_/g, " ")}: {v ? "yes" : "NO"}</Badge>)}</div>
                {r.incident_id && <Link className="text-link underline w-fit" to={`/agent/incidents?id=${r.incident_id}`}>Open incident</Link>}</>}</div>}
          </Card>); })}</div></>)}
    </div>
  );
}
