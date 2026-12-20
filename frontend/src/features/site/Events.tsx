import { Calendar, MapPin, Trophy } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Loading, LoadError, Page, SimNote } from "@/components/site/bits";
import { Button } from "@/components/ui/button";
import { Badge, Card, EmptyState } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { EventItem } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { usePageContext } from "@/lib/usePageContext";

export function Events() {
  const { user } = useAuth(); const nav = useNavigate();
  usePageContext("events");
  const [type, setType] = useState("");
  const { data, error, loading, reload } = useApi<{ items: EventItem[] }>(`/platform/events${type ? `?type=${type}` : ""}`);
  const { data: reg, reload: reloadReg } = useApi<{ items: { ref: string }[] }>(user ? "/platform/items?kind=event_registration" : null, [user?.id]);
  const registered = new Set(reg?.items.map(i => i.ref));
  const toggle = async (id: string) => {
    if (!user) { nav("/login", { state: { from: "/events" } }); return; }
    if (registered.has(id)) await api(`/platform/items?kind=event_registration&ref=${id}`, { method: "DELETE" }); else await api("/platform/items", { method: "POST", body: JSON.stringify({ kind: "event_registration", ref: id }) });
    await reloadReg();
  };
  return (
    <Page title="Events & hackathons" intro="Workshops, webinars and build sprints." actions={<SimNote>Sample events: registering only records interest in this demo.</SimNote>}>
      <div className="flex gap-2 mb-6 flex-wrap">{["", "Hackathon", "Workshop", "Webinar"].map(t => <button key={t || "all"} aria-pressed={type === t} onClick={() => setType(t)} className={"h-10 px-4 rounded-sm font-semibold border " + (type === t ? "bg-secondary border-primary" : "bg-surface-high border-outline-strong hover:bg-surface")}>{t || "All"}</button>)}</div>
      {loading ? <Loading /> : error ? <LoadError error={error} onRetry={reload} what="events" /> : data!.items.length === 0 ? <EmptyState title="No events" body="Nothing scheduled for this filter yet." /> : (
        <div className="grid gap-4 md:grid-cols-2">{data!.items.map(e => (
          <Card key={e.id} className="p-5 grid gap-3">
            <div className="flex items-center gap-2"><Badge tone="primary">{e.type}</Badge><Badge>{e.mode}</Badge></div>
            <h2 className="text-xl font-bold">{e.title}</h2><p className="text-on-surface-variant">{e.blurb}</p>
            <div className="flex flex-wrap gap-4 text-sm text-on-surface-variant"><span className="inline-flex items-center gap-1"><Calendar size={14} /> {new Date(e.date).toLocaleDateString("en-IN", { dateStyle: "medium" })}</span><span className="inline-flex items-center gap-1"><MapPin size={14} /> {e.mode}</span>{e.prize && <span className="inline-flex items-center gap-1"><Trophy size={14} /> {e.prize}</span>}</div>
            <Button variant={registered.has(e.id) ? "outline" : "primary"} onClick={() => toggle(e.id)}>{registered.has(e.id) ? "Registered (click to cancel)" : "Register interest"}</Button>
          </Card>))}</div>)}
    </Page>
  );
}
