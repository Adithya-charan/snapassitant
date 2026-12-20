import { Ticket as TicketIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge, Card, EmptyState, ErrorNote, Spinner } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/cn";
import { usePoll } from "@/lib/hooks";
import { patch, post, type Ticket } from "@/lib/types";

const STATUSES = ["open", "in_progress", "waiting_student", "resolved", "closed"] as const;
const tone = (s: string) => (s === "resolved" || s === "closed" ? "success" : s === "in_progress" ? "primary" : s === "waiting_student" ? "neutral" : "warning") as "success" | "primary" | "neutral" | "warning";
const ptone = (p: string) => (p === "high" ? "danger" : p === "low" ? "neutral" : "neutral") as "danger" | "neutral";

export function TicketsPage() {
  const { user } = useAuth();
  const staff = user?.role !== "student";
  const [filter, setFilter] = useState<string>("");
  const [sel, setSel] = useState<string | null>(null);
  const { data, error, loading, reload } = usePoll<Ticket[]>(`/tickets${filter ? `?status=${filter}` : ""}`, 8000);
  const [note, setNote] = useState(""); const [busy, setBusy] = useState(false); const [err, setErr] = useState<string | null>(null);
  const t = data?.find(x => x.id === sel) ?? null;
  const [tr, setTr] = useState<{ summary: string | null; messages: { role: string; content: string; created_at: string }[] } | null>(null);
  useEffect(() => {
    setTr(null); setErr(null);
    if (t && staff) api<typeof tr>(`/tickets/${t.id}/transcript`).then(setTr).catch(() => setTr({ summary: null, messages: [] }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [t?.id, staff]);

  const run = async (fn: () => Promise<unknown>) => { setBusy(true); setErr(null); try { await fn(); await reload(); } catch (e) { setErr(e instanceof ApiError ? e.message : "Update failed."); } finally { setBusy(false); } };

  return (
    <div className="h-full flex flex-col md:flex-row">
      <section className="md:w-[420px] shrink-0 md:border-r border-outline overflow-y-auto p-4 flex flex-col gap-3" aria-label="Tickets">
        <h1 className="text-2xl font-bold">{staff ? "Ticket management" : "My support tickets"}</h1>
        {staff && <div className="flex gap-1 flex-wrap" role="group" aria-label="Filter by status">
          {["", ...STATUSES].map(s => <button key={s} aria-pressed={filter === s} onClick={() => setFilter(s)} className={cn("h-9 px-3 rounded-xs text-sm font-semibold", filter === s ? "bg-primary text-on-primary" : "bg-surface-high text-on-surface-variant hover:text-on-surface")}>{s ? s.replace("_", " ") : "All"}</button>)}
        </div>}
        {error && <ErrorNote>{error}</ErrorNote>}
        {loading && !data && <Spinner />}
        {data?.length === 0 && <Card><EmptyState icon={<TicketIcon size={32} />} title="No tickets" body={staff ? "Tickets appear here when a student escalates or requests a callback." : "If the assistant can't solve something, a ticket is created for you automatically."} /></Card>}
        {data?.map(x => (
          <button key={x.id} onClick={() => setSel(x.id)} className="text-left">
            <Card className={cn("p-4 transition-colors duration-base hover:bg-surface-high", sel === x.id && "border-primary")}>
              <div className="flex gap-2 items-start"><div className="font-bold min-w-0 mr-auto truncate">{x.title}</div><Badge tone={tone(x.status)}>{x.status.replace("_", " ")}</Badge></div>
              <div className="text-sm text-on-surface-variant mt-1 flex gap-2 flex-wrap items-center">{staff && x.student_name}<Badge tone={ptone(x.priority)}>{x.priority}</Badge>{new Date(x.created_at).toLocaleDateString()}</div>
            </Card>
          </button>))}
      </section>
      <section className="flex-1 min-w-0 overflow-y-auto p-6" aria-label="Ticket detail">
        {!t ? <EmptyState icon={<TicketIcon size={32} />} title="Select a ticket" body="Details, notes and status appear here." /> : (
          <div className="max-w-2xl flex flex-col gap-4">
            <div><h2 className="text-xl font-bold">{t.title}</h2><div className="text-sm text-on-surface-variant">{t.category?.replace("_", " ")} · {staff && `${t.student_name} · `}assigned to {t.assigned_agent ?? "nobody yet"}{t.sla_due_at ? ` · response due ${new Date(t.sla_due_at).toLocaleString()}` : ""}</div></div>
            <Card className="p-4"><div className="text-sm font-bold mb-1">Resolution notes</div><pre className="whitespace-pre-wrap font-sans text-[15px] text-on-surface-variant">{t.resolution_notes ?? "No notes yet."}</pre></Card>
            {staff && (<>
              <div className="flex gap-2 flex-wrap" role="group" aria-label="Set status">{STATUSES.map(s => <Button key={s} size="sm" variant={t.status === s ? "primary" : "outline"} disabled={busy || t.status === s} onClick={() => run(() => api(`/tickets/${t.id}`, patch({ status: s })))}>{s.replace("_", " ")}</Button>)}</div>
              <form className="flex gap-2" onSubmit={e => { e.preventDefault(); run(async () => { await api(`/tickets/${t.id}/notes`, post({ note })); setNote(""); }); }}>
                <label className="sr-only" htmlFor="note">Resolution note</label>
                <input id="note" value={note} onChange={e => setNote(e.target.value)} maxLength={2000} placeholder="Add a resolution note (required to resolve)…" className="flex-1 h-11 rounded-sm bg-surface-low border border-outline-strong px-3 focus:border-primary outline-none" />
                <Button type="submit" disabled={busy || !note.trim()}>Add note</Button>
              </form>
              {err && <ErrorNote>{err}</ErrorNote>}
              <details className="rounded-sm bg-surface-low border border-outline p-4 text-sm" open>
                <summary className="font-bold cursor-pointer">Conversation &amp; AI summary</summary>
                {!tr ? <div className="mt-2"><Spinner /></div> : (<>
                  {tr.summary && <p className="mt-2 text-on-surface-variant">{tr.summary}</p>}
                  <div className="mt-3 flex flex-col gap-2 max-h-72 overflow-y-auto">{tr.messages.filter(m => m.role !== "system").map((m, i) => <div key={i} className={cn("rounded-sm px-3 py-2", m.role === "student" ? "bg-secondary/50" : "bg-surface")}><b className="text-xs text-on-surface-variant block">{m.role === "student" ? t.student_name : "AI assistant"}</b>{m.content}</div>)}</div>
                </>)}
              </details>
            </>)}
          </div>)}
      </section>
    </div>
  );
}
