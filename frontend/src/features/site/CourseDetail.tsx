import { CheckCircle2, Lock, PlayCircle, Star } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { inr, Loading, LoadError, Page, SimNote } from "@/components/site/bits";
import { Button } from "@/components/ui/button";
import { Badge, Card, ErrorNote } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { post, type CourseDetail as CD } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { usePageContext } from "@/lib/usePageContext";

export function CourseDetail() {
  const { code = "" } = useParams();
  const { user } = useAuth();
  const nav = useNavigate();
  usePageContext("course", code);
  const { data: c, error, loading, reload } = useApi<CD>(user ? `/platform/courses/${code}` : `/platform/courses/${code}/preview`, [user?.id]);
  const [busy, setBusy] = useState(false); const [err, setErr] = useState<string | null>(null);
  const enroll = async () => {
    if (!user) { nav("/login", { state: { from: `/courses/${code}` } }); return; }
    setBusy(true); setErr(null);
    try { await api(`/platform/courses/${code}/enroll`, post()); await reload(); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Enrolment failed."); } finally { setBusy(false); }
  };
  if (loading) return <Page title="Course"><Loading label="Loading course" /></Page>;
  if (error || !c) return <Page title="Course"><LoadError error={error ?? new ApiError(404, "Course not found")} onRetry={reload} what="this course" /></Page>;
  const done = new Set(c.lessons_done);
  const first = c.modules[0]?.lessons[0];
  return (
    <Page title={c.title} intro={c.tagline}>
      <div className="grid gap-8 lg:grid-cols-[1fr_340px]">
        <div className="grid gap-6 order-2 lg:order-1">
          <h2 className="text-2xl font-bold">Curriculum</h2>
          {c.modules.map(m => (
            <Card key={m.title} className="overflow-hidden">
              <div className="px-5 py-3 font-bold bg-surface-high/60">{m.title}</div>
              <ul>{m.lessons.map(l => {
                const open = l.preview || c.access.allowed;
                return (
                  <li key={l.id} className="border-t border-outline">
                    <Link to={`/learn/${c.code}/${l.id}`} className="flex items-center gap-3 px-5 py-3 hover:bg-surface-high/50 transition-colors">
                      {done.has(l.id) ? <CheckCircle2 size={18} className="text-success" /> : open ? <PlayCircle size={18} className="text-primary" /> : <Lock size={18} className="text-on-surface-muted" />}
                      <span className="flex-1">{l.title}</span>
                      {l.preview && <Badge tone="primary">Free preview</Badge>}
                      <span className="text-sm text-on-surface-variant">{l.minutes} min</span>
                    </Link>
                  </li>);
              })}</ul>
            </Card>))}
        </div>
        <aside className="order-1 lg:order-2"><Card className="p-5 grid gap-4 lg:sticky lg:top-24">
          <div className="text-3xl font-extrabold">{inr(c.price_inr)}</div>
          <div className="grid gap-1 text-sm text-on-surface-variant">
            <div className="flex items-center gap-1"><Star size={14} className="text-warning" /> {c.rating} · {c.learners.toLocaleString("en-IN")} learners</div>
            <div>{c.level} · {c.weeks} weeks · {c.lesson_count} lessons</div><div>Instructor: {c.instructor}</div>
          </div>
          {c.enrolled && !c.access.allowed && (
            <div role="status" className="rounded-sm border border-warning/40 bg-warning/10 text-warning text-sm p-3" data-testid="access-warning">You're enrolled, but your access isn't active yet ({c.access.code.replace(/_/g, " ").toLowerCase()}). Lessons beyond the preview are locked. The ResolveIQ assistant can look into it.</div>)}
          {c.access.allowed ? <Link to={first ? `/learn/${c.code}/${first.id}` : "#"}><Button className="w-full" size="lg">Continue learning</Button></Link>
            : c.enrolled ? <Link to={first ? `/learn/${c.code}/${first.id}` : "#"}><Button className="w-full" variant="outline" size="lg">Open first lesson</Button></Link>
              : <Button className="w-full" size="lg" onClick={enroll} disabled={busy}>{busy ? "Enrolling…" : c.price_inr === 0 ? "Enrol for free" : `Enrol, ${inr(c.price_inr)}`}</Button>}
          {!c.enrolled && c.price_inr > 0 && <SimNote>Demo checkout: no real payment is taken.</SimNote>}
          {err && <ErrorNote>{err}</ErrorNote>}
        </Card></aside>
      </div>
    </Page>
  );
}
