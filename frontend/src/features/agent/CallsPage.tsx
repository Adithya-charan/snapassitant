import { Headset } from "lucide-react";
import { Link } from "react-router-dom";
import { Badge, Card, EmptyState, ErrorNote, Spinner } from "@/components/ui/primitives";
import { usePoll } from "@/lib/hooks";

interface CallRow { id: string; student: string; status: string; video: boolean; created_at: string; duration_seconds: number | null; end_reason: string | null; ticket_id: string | null; conversation_id: string }
const fmt = (s: number | null) => (s === null ? "—" : `${Math.floor(s / 60)}m ${s % 60}s`);
const tone = (s: string) => (s === "ended" ? "success" : s === "missed" || s === "failed" ? "danger" : "warning") as "success" | "danger" | "warning";

export function CallsPage() {
  const { data, error, loading } = usePoll<CallRow[]>("/agent/calls", 10000);
  return (
    <div className="h-full overflow-y-auto p-6">
      <h1 className="text-2xl font-bold mb-4">Call history</h1>
      {error && <ErrorNote>{error}</ErrorNote>}
      {loading && !data && <Spinner />}
      {data?.length === 0 && <Card><EmptyState icon={<Headset size={32} />} title="No calls yet" body="Calls you accept appear here with duration and outcome." /></Card>}
      <div className="grid gap-gutter max-w-3xl">
        {data?.map(c => (
          <Card key={c.id} className="p-4 flex items-center gap-3 flex-wrap">
            <div className="mr-auto min-w-0"><div className="font-bold">{c.student}</div><div className="text-sm text-on-surface-variant">{new Date(c.created_at).toLocaleString()} · {fmt(c.duration_seconds)}{c.video ? " · video" : ""}{c.end_reason ? ` · ${c.end_reason.replace(/_/g, " ")}` : ""}</div></div>
            <Badge tone={tone(c.status)}>{c.status}</Badge>
            <Link className="text-sm text-link hover:underline underline-offset-4" to="/agent/tickets">Tickets</Link>
          </Card>))}
      </div>
    </div>
  );
}
