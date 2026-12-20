import { Card, ErrorNote, Spinner } from "@/components/ui/primitives";
import { usePoll } from "@/lib/hooks";

interface Overview { conversations: number; escalated_conversations: number; resolved_by_ai: number; escalation_rate: number; open_tickets: number }
interface Recurring { top_categories: { category: string; count: number }[]; most_failed_steps: { step_id: string; failures: number }[] }
type Gap = { query: string; reason: string; count: number };
type Reason = { reason: string; count: number };

function Bars({ rows, label, ready }: { rows: { name: string; n: number }[]; label: string; ready: boolean }) {
  const max = Math.max(1, ...rows.map(r => r.n));
  if (!ready) return <Spinner />;
  if (!rows.length) return <p className="text-sm text-on-surface-variant">No data yet.</p>;
  return <div role="list" aria-label={label} className="flex flex-col gap-2">{rows.map(r => (
    <div role="listitem" key={r.name} className="grid grid-cols-[minmax(0,1fr)_auto] gap-2 items-center text-sm">
      <div><div className="flex justify-between mb-1"><span className="truncate">{r.name}</span></div><div className="h-2 rounded-full bg-surface-high"><div className="h-2 rounded-full bg-primary" style={{ width: `${(r.n / max) * 100}%` }} /></div></div>
      <b>{r.n}</b></div>))}</div>;
}

export function AnalyticsPage() {
  const o = usePoll<Overview>("/analytics/overview", 15000), r = usePoll<Recurring>("/analytics/recurring-issues", 15000);
  const g = usePoll<Gap[]>("/analytics/kb-gaps", 15000), e = usePoll<Reason[]>("/analytics/escalation-reasons", 15000);
  const stat = (l: string, v: string | number | undefined) => <Card className="p-4"><div className="text-sm text-on-surface-variant">{l}</div><div className="text-3xl font-extrabold tracking-tight2">{v ?? "—"}</div></Card>;
  return (
    <div className="h-full overflow-y-auto p-6 flex flex-col gap-gutter">
      <h1 className="text-2xl font-bold">Support analytics</h1>
      {o.error && <ErrorNote>{o.error}</ErrorNote>}
      {!o.data && !o.error && <Spinner />}
      <div className="grid gap-gutter grid-cols-2 lg:grid-cols-4">
        {stat("Conversations", o.data?.conversations)}{stat("Resolved by AI", o.data?.resolved_by_ai)}
        {stat("Escalation rate", o.data ? `${Math.round(o.data.escalation_rate * 100)}%` : undefined)}{stat("Open tickets", o.data?.open_tickets)}
      </div>
      <div className="grid gap-gutter lg:grid-cols-2">
        <Card className="p-5"><h2 className="font-bold mb-3">Recurring issue categories</h2><Bars ready={!!r.data} label="Categories" rows={(r.data?.top_categories ?? []).map(c => ({ name: c.category.replace("_", " "), n: c.count }))} /></Card>
        <Card className="p-5"><h2 className="font-bold mb-3">Most-failed troubleshooting steps</h2><Bars ready={!!r.data} label="Failed steps" rows={(r.data?.most_failed_steps ?? []).map(c => ({ name: c.step_id, n: c.failures }))} /><p className="text-xs text-on-surface-variant mt-3">Steps that often fail are candidates for rewriting in the knowledge base.</p></Card>
        <Card className="p-5"><h2 className="font-bold mb-3">Why conversations escalate</h2><Bars ready={!!e.data} label="Reasons" rows={(e.data ?? []).map(c => ({ name: c.reason.replace("_", " "), n: c.count }))} /></Card>
        <Card className="p-5"><h2 className="font-bold mb-3">Knowledge-base gaps</h2>{g.data?.length ? <ul className="flex flex-col gap-2 text-sm">{g.data.map(x => <li key={x.query + x.reason} className="flex gap-2"><span className="mr-auto">{x.query}</span><span className="text-on-surface-variant">{x.reason.replace("_", " ")} · ×{x.count}</span></li>)}</ul> : <p className="text-sm text-on-surface-variant">No unanswered questions recorded yet.</p>}</Card>
      </div>
    </div>
  );
}
