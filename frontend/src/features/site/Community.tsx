import { Heart, MessageCircle } from "lucide-react";
import { useState } from "react";
import { area, field, Loading, LoadError, Page, SignInPrompt } from "@/components/site/bits";
import { Button } from "@/components/ui/button";
import { Badge, Card, EmptyState, ErrorNote } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Post, PostDetail } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { usePageContext } from "@/lib/usePageContext";

const TAGS = ["general", "help", "projects", "careers"];
const when = (s: string) => new Date(s).toLocaleDateString("en-IN", { dateStyle: "medium" });

function Thread({ id, onChange }: { id: string; onChange: () => void }) {
  const { data, error, loading, reload } = useApi<PostDetail>(`/platform/community/posts/${id}`);
  const [text, setText] = useState(""); const [err, setErr] = useState<string | null>(null); const [busy, setBusy] = useState(false);
  if (loading) return <Loading />;
  if (error || !data) return <LoadError error={error!} onRetry={reload} what="this thread" />;
  const reply = async () => { setBusy(true); setErr(null); try { await api(`/platform/community/posts/${id}/replies`, { method: "POST", body: JSON.stringify({ body: text }) }); setText(""); await reload(); onChange(); } catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't reply."); } finally { setBusy(false); } };
  return (
    <div className="grid gap-3 pt-3 border-t border-outline mt-3">
      {data.replies_list.length === 0 && <p className="text-on-surface-variant text-sm">No replies yet. Be the first.</p>}
      {data.replies_list.map(r => <div key={r.id} className="rounded-sm bg-surface-low border border-outline p-3"><div className="text-xs text-on-surface-muted mb-1">{r.author} · {when(r.created_at)}</div>{r.body}</div>)}
      <div className="flex gap-2"><input className={field} value={text} onChange={e => setText(e.target.value)} placeholder="Write a reply…" maxLength={2000} aria-label="Reply" /><Button onClick={reply} disabled={busy || text.trim().length < 2}>Reply</Button></div>
      {err && <ErrorNote>{err}</ErrorNote>}
    </div>
  );
}

export function Community() {
  const { user } = useAuth();
  usePageContext("community");
  const [tag, setTag] = useState("");
  const { data, error, loading, reload, setData } = useApi<{ items: Post[] }>(user ? `/platform/community/posts${tag ? `?tag=${tag}` : ""}` : null, [user?.id]);
  const [open, setOpen] = useState<string | null>(null);
  const [f, setF] = useState({ title: "", body: "", tag: "general" }); const [err, setErr] = useState<string | null>(null); const [busy, setBusy] = useState(false);
  if (!user) return <Page title="Student community"><SignInPrompt what="join the community" /></Page>;
  const create = async () => { setBusy(true); setErr(null); try { await api("/platform/community/posts", { method: "POST", body: JSON.stringify(f) }); setF({ title: "", body: "", tag: "general" }); await reload(); } catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't post."); } finally { setBusy(false); } };
  const like = async (p: Post) => { const r = await api<{ likes: number; liked: boolean }>(`/platform/community/posts/${p.id}/like`, { method: "POST" }); setData(d => d && { items: d.items.map(x => x.id === p.id ? { ...x, likes: r.likes, liked: r.liked } : x) }); };
  return (
    <Page title="Student community" intro="Ask questions, share what you're building and help each other. Be kind and keep it on topic.">
      <Card className="p-5 grid gap-3 mb-8">
        <h2 className="font-bold text-lg">Start a discussion</h2>
        <input className={field} placeholder="Title (optional)" value={f.title} maxLength={160} onChange={e => setF({ ...f, title: e.target.value })} aria-label="Title" />
        <textarea className={area} rows={3} placeholder="What would you like to ask or share?" value={f.body} maxLength={2000} onChange={e => setF({ ...f, body: e.target.value })} aria-label="Post body" />
        <div className="flex flex-wrap gap-2 items-center"><select className={field + " w-auto"} value={f.tag} onChange={e => setF({ ...f, tag: e.target.value })} aria-label="Tag">{TAGS.map(t => <option key={t}>{t}</option>)}</select><Button onClick={create} disabled={busy || f.body.trim().length < 2}>Post</Button></div>
        {err && <ErrorNote>{err}</ErrorNote>}
      </Card>
      <div className="flex gap-2 mb-4 flex-wrap">{["", ...TAGS].map(t => <button key={t || "all"} aria-pressed={tag === t} onClick={() => setTag(t)} className={"h-9 px-3 rounded-sm text-sm font-semibold border " + (tag === t ? "bg-secondary border-primary" : "bg-surface-high border-outline-strong hover:bg-surface")}>{t || "All"}</button>)}</div>
      {loading ? <Loading /> : error ? <LoadError error={error} onRetry={reload} what="posts" /> : data!.items.length === 0 ? <EmptyState title="No posts yet" body="Start the first discussion above." /> : (
        <div className="grid gap-3">{data!.items.map(p => (
          <Card key={p.id} className="p-5">
            <div className="flex items-center gap-2 text-xs text-on-surface-muted mb-1"><Badge>{p.tag}</Badge>{p.author} · {when(p.created_at)}</div>
            {p.title && <h2 className="font-bold text-lg">{p.title}</h2>}<p className="text-on-surface-variant whitespace-pre-wrap">{p.body}</p>
            <div className="flex gap-2 mt-3"><Button size="sm" variant="ghost" onClick={() => like(p)} aria-pressed={p.liked}><Heart size={16} className={p.liked ? "fill-primary text-primary" : ""} /> {p.likes}</Button>
              <Button size="sm" variant="ghost" onClick={() => setOpen(o => (o === p.id ? null : p.id))} aria-expanded={open === p.id}><MessageCircle size={16} /> {p.replies} {p.replies === 1 ? "reply" : "replies"}</Button></div>
            {open === p.id && <Thread id={p.id} onChange={reload} />}
          </Card>))}</div>)}
    </Page>
  );
}
