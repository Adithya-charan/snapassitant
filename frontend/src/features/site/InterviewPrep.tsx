import { Check } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Loading, LoadError, Page } from "@/components/site/bits";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/useApi";
import { usePageContext } from "@/lib/usePageContext";

interface Topic { topic: string; questions: { index: number; q: string }[] }
export function InterviewPrep() {
  const { user } = useAuth();
  usePageContext("interview-prep");
  const { data, error, loading, reload } = useApi<{ items: Topic[] }>("/platform/interview/topics");
  const { data: done, reload: reloadDone } = useApi<{ items: { ref: string }[] }>(user ? "/platform/items?kind=prep_done" : null, [user?.id]);
  const [open, setOpen] = useState("javascript");
  const doneSet = new Set(done?.items.map(i => i.ref));
  const toggle = async (ref: string) => {
    if (!user) return;
    if (doneSet.has(ref)) await api(`/platform/items?kind=prep_done&ref=${encodeURIComponent(ref)}`, { method: "DELETE" });
    else await api("/platform/items", { method: "POST", body: JSON.stringify({ kind: "prep_done", ref }) });
    await reloadDone();
  };
  return (
    <Page title="Interview prep" intro="Question banks by topic. Mark what you've practised, then rehearse out loud in the AI mock interview.">
      {loading ? <Loading /> : error ? <LoadError error={error} onRetry={reload} what="question banks" /> : (
        <div className="grid gap-4">{data!.items.map(t => {
          const n = t.questions.filter(q => doneSet.has(`${t.topic}:${q.index}`)).length;
          return (
            <Card key={t.topic} className="overflow-hidden">
              <button className="w-full px-5 py-4 flex items-center gap-3 text-left" aria-expanded={open === t.topic} onClick={() => setOpen(o => (o === t.topic ? "" : t.topic))}>
                <h2 className="font-bold text-lg capitalize mr-auto">{t.topic.replace("-", " ")}</h2><span className="text-sm text-on-surface-variant">{user ? `${n}/${t.questions.length} practised` : `${t.questions.length} questions`}</span></button>
              {open === t.topic && <ul className="border-t border-outline">{t.questions.map(q => (
                <li key={q.index} className="px-5 py-3 flex flex-wrap items-center gap-3 border-b border-outline last:border-0">
                  <span className="flex-1 min-w-[220px]">{q.q}</span>
                  <Link to={`/mock-interview?topic=${t.topic}&q=${q.index}`}><Button size="sm" variant="outline">Practise</Button></Link>
                  <Button size="sm" variant={doneSet.has(`${t.topic}:${q.index}`) ? "secondary" : "ghost"} disabled={!user} title={user ? undefined : "Sign in to track progress"} onClick={() => toggle(`${t.topic}:${q.index}`)}>
                    {doneSet.has(`${t.topic}:${q.index}`) ? <><Check size={14} /> Done</> : "Mark done"}</Button>
                </li>))}</ul>}
            </Card>);
        })}</div>)}
    </Page>
  );
}
