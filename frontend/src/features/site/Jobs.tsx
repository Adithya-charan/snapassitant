import { Bookmark, BookmarkCheck, MapPin, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { field, Loading, LoadError, Page, SimNote } from "@/components/site/bits";
import { Button } from "@/components/ui/button";
import { Badge, Card, EmptyState } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { JobItem } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { usePageContext } from "@/lib/usePageContext";

export function Jobs() {
  const { user } = useAuth(); const nav = useNavigate();
  usePageContext("jobs");
  const [q, setQ] = useState(""); const [dq, setDq] = useState(""); const [type, setType] = useState("");
  useEffect(() => { const t = window.setTimeout(() => setDq(q.trim()), 250); return () => window.clearTimeout(t); }, [q]);
  const qs = new URLSearchParams({ ...(dq && { q: dq }), ...(type && { type }) }).toString();
  const { data, error, loading, reload } = useApi<{ items: JobItem[] }>(`/platform/jobs${qs ? "?" + qs : ""}`);
  const { data: mine, reload: reloadMine } = useApi<{ items: { kind: string; ref: string }[] }>(user ? "/platform/items" : null, [user?.id]);
  const has = (k: string, id: string) => !!mine?.items.some(i => i.kind === k && i.ref === id);
  const act = async (kind: "job_save" | "job_apply", id: string) => {
    if (!user) { nav("/login", { state: { from: "/jobs" } }); return; }
    if (has(kind, id) && kind === "job_save") await api(`/platform/items?kind=${kind}&ref=${id}`, { method: "DELETE" }); else await api("/platform/items", { method: "POST", body: JSON.stringify({ kind, ref: id }) });
    await reloadMine();
  };
  return (
    <Page title="Jobs & internships" intro="Browse openings, save the ones you like and apply." actions={<SimNote>Sample listings. "Apply" is a demo: nothing is sent to any employer.</SimNote>}>
      <form role="search" onSubmit={e => e.preventDefault()} className="flex flex-wrap gap-3 mb-6">
        <div className="relative flex-1 min-w-[220px]"><Search size={18} className="absolute left-4 top-1/2 -translate-y-1/2 text-on-surface-muted" aria-hidden /><input className={field + " pl-11"} placeholder="Search by title, company or skill" value={q} onChange={e => setQ(e.target.value)} aria-label="Search jobs" /></div>
        <select className={field + " w-auto"} value={type} onChange={e => setType(e.target.value)} aria-label="Type"><option value="">All types</option><option>Internship</option><option>Full-time</option></select>
      </form>
      {loading ? <Loading /> : error ? <LoadError error={error} onRetry={reload} what="jobs" /> : data!.items.length === 0 ? <EmptyState title="No openings match" body="Try another keyword." /> : (
        <div className="grid gap-3">{data!.items.map(j => (
          <Card key={j.id} className="p-5 flex flex-wrap items-center gap-4">
            <div className="min-w-0 mr-auto grid gap-1"><h2 className="text-lg font-bold">{j.title}</h2><div className="text-on-surface-variant">{j.company} · <span className="inline-flex items-center gap-1"><MapPin size={13} /> {j.location}</span> · {j.stipend}</div>
              <div className="flex flex-wrap gap-1.5 mt-1"><Badge tone="primary">{j.type}</Badge>{j.skills.map(s => <Badge key={s}>{s}</Badge>)}</div></div>
            <span className="text-sm text-on-surface-muted">{j.posted}</span>
            <Button variant="outline" size="sm" onClick={() => act("job_save", j.id)} aria-pressed={has("job_save", j.id)}>{has("job_save", j.id) ? <><BookmarkCheck size={16} /> Saved</> : <><Bookmark size={16} /> Save</>}</Button>
            <Button size="sm" disabled={has("job_apply", j.id)} onClick={() => act("job_apply", j.id)}>{has("job_apply", j.id) ? "Applied (demo)" : "Apply"}</Button>
          </Card>))}</div>)}
    </Page>
  );
}
