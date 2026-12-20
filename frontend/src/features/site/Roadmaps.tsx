import { Check, ChevronDown } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { CourseTile } from "./CourseTile";
import { Loading, LoadError, Page, SimNote } from "@/components/site/bits";
import { Button } from "@/components/ui/button";
import { Badge, Card } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Roadmap, RoadmapDetail } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { usePageContext } from "@/lib/usePageContext";

function Detail({ slug }: { slug: string }) {
  const { user } = useAuth();
  const nav = useNavigate();
  const { data, error, loading, reload } = useApi<RoadmapDetail>(`/platform/roadmaps/${slug}`);
  const { data: items, reload: reloadItems } = useApi<{ items: { kind: string; ref: string }[] }>(user ? "/platform/items?kind=roadmap_follow" : null, [user?.id]);
  const following = !!items?.items.some(i => i.ref === slug);
  const toggle = async () => {
    if (!user) { nav("/login", { state: { from: "/roadmaps" } }); return; }
    if (following) await api(`/platform/items?kind=roadmap_follow&ref=${slug}`, { method: "DELETE" }); else await api("/platform/items", { method: "POST", body: JSON.stringify({ kind: "roadmap_follow", ref: slug }) });
    await reloadItems();
  };
  if (loading) return <Loading />;
  if (error || !data) return <LoadError error={error!} onRetry={reload} what="this roadmap" />;
  return (
    <div className="grid gap-6 pt-4">
      <ol className="grid gap-2">{data.steps.map((s, i) => <li key={s} className="flex gap-3 items-start"><span className="mt-0.5 h-6 w-6 shrink-0 grid place-items-center rounded-full bg-secondary text-sm font-bold">{i + 1}</span><span>{s}</span></li>)}</ol>
      <div className="grid gap-3 sm:grid-cols-2">{data.course_cards.map(c => <CourseTile key={c.code} c={c} />)}</div>
      <div><Button variant={following ? "outline" : "primary"} onClick={toggle}>{following ? <><Check size={16} /> Following</> : "Follow this roadmap"}</Button></div>
    </div>
  );
}

export function Roadmaps() {
  usePageContext("roadmaps");
  const { data, error, loading, reload } = useApi<{ items: Roadmap[] }>("/platform/roadmaps");
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Page title="Career roadmaps" intro="A clear order to learn things in, with the courses that cover each stage." actions={<SimNote>Sample roadmaps for the demo.</SimNote>}>
      {loading ? <Loading /> : error ? <LoadError error={error} onRetry={reload} what="roadmaps" /> : (
        <div className="grid gap-4">{data!.items.map(r => (
          <Card key={r.slug} className="p-5">
            <button className="w-full flex items-center gap-4 text-left" aria-expanded={open === r.slug} onClick={() => setOpen(o => (o === r.slug ? null : r.slug))}>
              <div className="min-w-0 mr-auto"><h2 className="text-xl font-bold">{r.title}</h2><p className="text-on-surface-variant">{r.blurb}</p></div>
              <Badge>{r.months} months</Badge><Badge tone="primary">{r.step_count} steps</Badge>
              <ChevronDown className={"transition-transform duration-base " + (open === r.slug ? "rotate-180" : "")} aria-hidden />
            </button>
            {open === r.slug && <Detail slug={r.slug} />}
          </Card>))}</div>)}
      <p className="mt-8 text-on-surface-variant">Ready to start? <Link className="text-link underline" to="/courses">Browse all courses</Link>.</p>
    </Page>
  );
}
