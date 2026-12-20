import { Link } from "react-router-dom";
import { Loading, LoadError, Page, SignInPrompt, SimNote } from "@/components/site/bits";
import { ModelSelect } from "@/features/assistant/ModelSelect";
import { Badge, Card, EmptyState, ErrorNote } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Dashboard as D } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { usePageContext } from "@/lib/usePageContext";
import { useState } from "react";

export function Dashboard() {
  const { user, patchUser } = useAuth();
  usePageContext("profile");
  const { data, error, loading, reload } = useApi<D>(user ? "/platform/me/dashboard" : null, [user?.id]);
  const [err, setErr] = useState<string | null>(null);
  if (!user) return <Page title="My dashboard"><SignInPrompt what="see your dashboard" /></Page>;
  const setConsent = async (v: boolean) => {
    setErr(null);
    try { await api("/assistant/settings", { method: "PUT", body: JSON.stringify({ diagnostics_consent: v }) }); patchUser({ diagnostics_consent: v }); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't save."); }
  };
  return (
    <Page title={`Hi ${user.name.split(" ")[0]}`} intro="Your learning, your tests and your assistant settings." actions={<SimNote>Demo account data</SimNote>}>
      {loading ? <Loading /> : error ? <LoadError error={error} onRetry={reload} what="your dashboard" /> : (
        <div className="grid gap-6 lg:grid-cols-[1fr_380px]">
          <div className="grid gap-6 content-start">
            <section aria-labelledby="enr"><h2 id="enr" className="text-2xl font-bold mb-3">My courses</h2>
              {data!.enrolments.length === 0 ? <Card><EmptyState title="No courses yet" body="Enrol in a course to see your progress here." action={<Link className="text-link underline" to="/courses">Browse courses</Link>} /></Card> :
                <div className="grid gap-3">{data!.enrolments.map(e => (
                  <Link key={e.course.code} to={`/courses/${e.course.code}`}><Card className="p-4 hover:border-primary/60 transition-colors"><div className="flex items-center gap-3"><div className="font-bold mr-auto">{e.course.title}</div><span className="text-sm text-on-surface-variant">{e.done}/{e.total} lessons</span></div>
                    <div className="h-2 rounded-full bg-surface-high mt-3 overflow-hidden" role="progressbar" aria-valuenow={e.done} aria-valuemin={0} aria-valuemax={e.total}><div className="h-full bg-primary" style={{ width: `${Math.round((100 * e.done) / Math.max(1, e.total))}%` }} /></div></Card></Link>))}</div>}
            </section>
            <section aria-labelledby="tst"><h2 id="tst" className="text-2xl font-bold mb-3">Test attempts</h2>
              {data!.tests.length === 0 ? <Card><EmptyState title="No attempts yet" body="Take a mock test to see your scores." action={<Link className="text-link underline" to="/mock-tests">Mock tests</Link>} /></Card> :
                <Card>{data!.tests.map(t => <div key={t.id} className="flex items-center gap-3 px-4 py-3 border-b border-outline last:border-0"><span className="font-semibold mr-auto">{t.title}</span>
                  <Badge tone={t.status === "submitted" ? "success" : t.status === "failed" ? "danger" : "warning"}>{t.status.replace("_", " ")}</Badge>{t.score !== null && <span className="font-bold">{t.score}/{t.total}</span>}</div>)}</Card>}
            </section>
            <section aria-labelledby="act" className="grid grid-cols-2 sm:grid-cols-4 gap-3" ><h2 id="act" className="sr-only">Activity</h2>
              {[["Saved jobs", "job_save"], ["Applications (demo)", "job_apply"], ["Events", "event_registration"], ["Roadmaps", "roadmap_follow"]].map(([l, k]) => <Card key={k} className="p-4"><div className="text-3xl font-extrabold">{data!.counts[k] ?? 0}</div><div className="text-sm text-on-surface-variant">{l}</div></Card>)}</section>
          </div>
          <aside className="grid gap-6 content-start">
            <Card className="p-5 grid gap-3"><h2 className="text-xl font-bold">AI assistant</h2><ModelSelect />
              <Link to="/student" className="text-link underline text-sm">Open the full support page</Link></Card>
            <Card className="p-5 grid gap-3"><h2 className="text-xl font-bold">Automatic problem detection</h2>
              <p className="text-sm text-on-surface-variant">When on, your browser sends ResolveIQ short status signals: page name, failed requests, video/test/AI states, error types. <strong>Never</strong> page content, what you type, cookies, passwords or tokens. Off by default, and you can turn it off at any time.</p>
              <label className="flex items-center gap-3 font-semibold cursor-pointer"><input type="checkbox" className="h-5 w-5 accent-[#EE11BD]" checked={!!user.diagnostics_consent} onChange={e => setConsent(e.target.checked)} data-testid="consent-toggle" /> Let ResolveIQ watch for problems</label>
              {err && <ErrorNote>{err}</ErrorNote>}
            </Card>
            <Card className="p-5 text-sm grid gap-1"><h2 className="text-xl font-bold mb-1">Profile</h2><div>{data!.profile.name}</div><div className="text-on-surface-variant">{data!.profile.email}</div><div className="text-on-surface-variant">Platform record: {data!.profile.record}</div></Card>
          </aside>
        </div>)}
    </Page>
  );
}
