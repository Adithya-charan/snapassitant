import { Search } from "lucide-react";
import { useEffect, useState } from "react";
import { CourseTile } from "./CourseTile";
import { field, Loading, LoadError, Page, SimNote } from "@/components/site/bits";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/primitives";
import type { CourseCard } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { usePageContext } from "@/lib/usePageContext";

const LEVELS = ["Beginner", "Intermediate", "Advanced"];
export function Courses() {
  usePageContext("courses");
  const [q, setQ] = useState(""); const [dq, setDq] = useState(""); const [level, setLevel] = useState(""); const [free, setFree] = useState(false);
  useEffect(() => { const t = window.setTimeout(() => setDq(q.trim()), 250); return () => window.clearTimeout(t); }, [q]);
  const qs = new URLSearchParams({ ...(dq && { q: dq }), ...(level && { level }), ...(free && { free: "true" }) }).toString();
  const { data, error, loading, reload } = useApi<{ items: CourseCard[] }>(`/platform/courses${qs ? "?" + qs : ""}`);
  const clear = () => { setQ(""); setLevel(""); setFree(false); };
  return (
    <Page title="Courses" intro="Pick a course, preview the first lesson for free, and track your progress." actions={<SimNote>Sample catalogue. Enrolment uses a simulated payment.</SimNote>}>
      <form role="search" onSubmit={e => e.preventDefault()} className="flex flex-wrap gap-3 mb-8">
        <div className="relative flex-1 min-w-[220px]"><Search size={18} className="absolute left-4 top-1/2 -translate-y-1/2 text-on-surface-muted" aria-hidden />
          <input className={field + " pl-11"} placeholder="Search courses, e.g. React or Python" value={q} onChange={e => setQ(e.target.value)} aria-label="Search courses" /></div>
        <select className={field + " w-auto"} value={level} onChange={e => setLevel(e.target.value)} aria-label="Level"><option value="">All levels</option>{LEVELS.map(l => <option key={l}>{l}</option>)}</select>
        <label className="h-12 inline-flex items-center gap-2 px-4 rounded-sm border border-outline-strong bg-surface-low cursor-pointer select-none"><input type="checkbox" checked={free} onChange={e => setFree(e.target.checked)} className="accent-[#EE11BD] h-4 w-4" /> Free only</label>
      </form>
      {loading ? <Loading label="Loading courses" /> : error ? <LoadError error={error} onRetry={reload} what="courses" /> :
        data!.items.length === 0 ? <EmptyState title="No courses match" body="Try a different search or clear the filters." action={<Button variant="outline" onClick={clear}>Clear filters</Button>} /> :
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">{data!.items.map(c => <CourseTile key={c.code} c={c} />)}</div>}
    </Page>
  );
}
