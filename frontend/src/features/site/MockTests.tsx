import { Clock, ListChecks } from "lucide-react";
import { Link } from "react-router-dom";
import { Loading, LoadError, Page, SimNote } from "@/components/site/bits";
import { Button } from "@/components/ui/button";
import { Badge, Card } from "@/components/ui/primitives";
import type { TestCard } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { usePageContext } from "@/lib/usePageContext";

export function MockTests() {
  usePageContext("mock-test");
  const { data, error, loading, reload } = useApi<{ items: TestCard[] }>("/platform/tests");
  return (
    <Page title="Mock tests" intro="Timed multiple-choice tests. Answers autosave as you go; you decide when to submit." actions={<SimNote>Sample question sets for the demo.</SimNote>}>
      {loading ? <Loading /> : error ? <LoadError error={error} onRetry={reload} what="tests" /> : (
        <div className="grid gap-4 grid-cols-1 md:grid-cols-2">{data!.items.map(t => (
          <Card key={t.code} className="p-5 grid gap-3 min-w-0">
            <div className="flex items-center gap-2"><h2 className="text-xl font-bold mr-auto">{t.title}</h2><Badge>{t.level}</Badge></div>
            <div className="flex gap-4 text-on-surface-variant text-sm"><span className="inline-flex items-center gap-1"><ListChecks size={14} /> {t.questions} questions</span><span className="inline-flex items-center gap-1"><Clock size={14} /> {t.minutes} min</span></div>
            <Link to={`/mock-tests/${t.code}`}><Button>Start or resume</Button></Link>
          </Card>))}</div>)}
    </Page>
  );
}
