import { BookOpen, Search, Upload } from "lucide-react";
import { useRef, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Badge, Card, EmptyState, ErrorNote, Spinner } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { usePoll } from "@/lib/hooks";
import { post } from "@/lib/types";

interface Doc { id: string; title: string; category: string | null; status: string; sample: boolean; chunks: number }
interface Hit { title: string; section: string; similarity: number; text: string; chunk_id: string }

export function KnowledgePage() {
  const { user } = useAuth();
  const { data, error, reload } = usePoll<Doc[]>("/kb/documents", 15000);
  const [q, setQ] = useState(""); const [hits, setHits] = useState<Hit[] | null>(null); const [busy, setBusy] = useState(false); const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);

  async function search(e: FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null);
    try { setHits(await api<Hit[]>("/kb/search", post({ query: q, top_k: 5 }))); } catch (x) { setErr(x instanceof ApiError ? x.message : "Search failed."); } finally { setBusy(false); }
  }
  async function upload(f: File) {
    setBusy(true); setErr(null); setNote(null);
    try { const fd = new FormData(); fd.append("file", f); const r = await api<{ title: string; status: string }>("/kb/documents", { method: "POST", body: fd }); setNote(`${r.title}: ${r.status}`); await reload(); }
    catch (x) { setErr(x instanceof ApiError ? x.message : "Upload failed."); } finally { setBusy(false); if (file.current) file.current.value = ""; }
  }
  return (
    <div className="h-full overflow-y-auto p-6 flex flex-col gap-gutter">
      <div className="flex items-center gap-3 flex-wrap"><h1 className="text-2xl font-bold mr-auto">Knowledge base</h1>
        {user?.role === "admin" && <><input ref={file} type="file" accept=".md,.txt,.pdf,.docx" hidden onChange={e => e.target.files?.[0] && upload(e.target.files[0])} aria-label="Upload document" />
          <Button variant="outline" disabled={busy} onClick={() => file.current?.click()}><Upload size={16} /> Upload document</Button></>}
      </div>
      {(error || err) && <ErrorNote>{error || err}</ErrorNote>}
      {note && <div className="text-sm text-success" role="status">{note}</div>}
      <Card className="p-4"><form onSubmit={search} className="flex gap-2"><label className="sr-only" htmlFor="kbq">Test a search</label>
        <input id="kbq" value={q} onChange={e => setQ(e.target.value)} placeholder="Test what the assistant would retrieve…" className="flex-1 h-11 rounded-sm bg-surface-low border border-outline-strong px-3 focus:border-primary outline-none" />
        <Button type="submit" disabled={busy || q.trim().length < 2}><Search size={16} /> Search</Button></form>
        {hits && <div className="mt-3 flex flex-col gap-2">{hits.length === 0 ? <p className="text-sm text-on-surface-variant">Nothing above the similarity threshold — the assistant would say it doesn't know.</p> : hits.map(h => <div key={h.chunk_id} className="rounded-sm bg-surface-low p-3 text-sm"><div className="font-bold">{h.title} › {h.section.split(" > ").slice(-1)[0]} <span className="text-on-surface-variant font-normal">· similarity {h.similarity}</span></div><p className="text-on-surface-variant line-clamp-3">{h.text}</p></div>)}</div>}
      </Card>
      {!data && !error && <Spinner />}
      {data?.length === 0 && <Card><EmptyState icon={<BookOpen size={32} />} title="No documents" body="Run the ingest script or upload markdown, text, PDF or DOCX." /></Card>}
      <div className="grid gap-gutter md:grid-cols-2">{data?.map(d => <Card key={d.id} className="p-4 flex items-center gap-3"><div className="mr-auto min-w-0"><div className="font-bold truncate">{d.title}</div><div className="text-sm text-on-surface-variant">{d.category?.replace("_", " ") ?? "general"} · {d.chunks} chunks</div></div>{d.sample && <Badge>sample</Badge>}</Card>)}</div>
    </div>
  );
}
