import { Bot, Send } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { trackAi } from "./aiTrack";
import { field, Page, SignInPrompt } from "@/components/site/bits";
import { Button } from "@/components/ui/button";
import { Card, ErrorNote, Spinner } from "@/components/ui/primitives";
import { RichText } from "@/components/ui/RichText";
import { api, ApiError } from "@/lib/api";
import { openAssistant } from "@/lib/assistantBus";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/cn";
import type { ModelInfo } from "@/lib/types";
import { usePageContext } from "@/lib/usePageContext";

interface Msg { role: "user" | "assistant"; content: string; model?: ModelInfo }
const IDEAS = ["Explain closures in JavaScript with an example", "How do I prepare for a DSA interview in 4 weeks?", "What is the difference between SQL INNER and LEFT JOIN?"];

export function Snappie() {
  const { user } = useAuth();
  usePageContext("snappie");
  const [msgs, setMsgs] = useState<Msg[]>([]); const [draft, setDraft] = useState(""); const [busy, setBusy] = useState(false); const [err, setErr] = useState<ApiError | null>(null);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs.length, busy]);
  if (!user) return <Page title="Snappie AI"><SignInPrompt what="chat with Snappie" /></Page>;

  async function send(text: string) {
    if (!text.trim() || busy) return;
    const history = msgs.slice(-8).map(({ role, content }) => ({ role, content }));
    setMsgs(m => [...m, { role: "user", content: text }]); setDraft(""); setBusy(true); setErr(null);
    try {
      const r = await trackAi("snappie", () => api<{ reply: string; model: ModelInfo }>("/platform/snappie/chat", { method: "POST", body: JSON.stringify({ message: text, history }) }, { timeoutMs: 120000 }));
      setMsgs(m => [...m, { role: "assistant", content: r.reply, model: r.model }]);
    } catch (e) { setErr(e instanceof ApiError ? e : new ApiError(0, "Snappie failed.")); setDraft(text); setMsgs(m => m.slice(0, -1)); }
    finally { setBusy(false); }
  }
  return (
    <Page title="Snappie AI" intro="Your coding and career tutor. It answers with the AI model you choose in the assistant's settings." >
      <Card className="flex flex-col min-h-[520px] max-h-[70vh]">
        <div className="flex-1 overflow-y-auto p-4 md:p-6 grid gap-3 content-start" aria-live="polite">
          {msgs.length === 0 && (
            <div className="grid gap-3 place-items-center text-center py-10"><Bot size={32} className="text-primary" /><p className="text-on-surface-variant">Ask a coding question, or try one of these:</p>
              <div className="flex flex-wrap gap-2 justify-center">{IDEAS.map(i => <button key={i} onClick={() => send(i)} className="rounded-sm bg-surface-high border border-outline-strong px-3 py-2 text-sm font-semibold hover:bg-surface text-left">{i}</button>)}</div></div>)}
          {msgs.map((m, i) => (
            <div key={i} className={m.role === "user" ? "flex justify-end" : "flex justify-start"}>
              <div className={cn("max-w-[88%] px-4 py-3 rounded-lg", m.role === "user" ? "bg-secondary rounded-br-sm" : "bg-surface-high border border-outline rounded-bl-sm")}>
                <RichText text={m.content} />
                {m.model && <div className="mt-2 text-xs text-on-surface-muted">Answered by {m.model.model} ({m.model.provider}){m.model.fallback_from ? ` · fell back from ${m.model.fallback_from}` : ""}</div>}
              </div>
            </div>))}
          {busy && <div className="flex items-center gap-2 text-on-surface-variant text-sm" role="status"><Spinner label="Thinking" /> Snappie is thinking…</div>}
          <div ref={end} />
        </div>
        <div className="border-t border-outline p-3 grid gap-2">
          {err && <ErrorNote><span data-testid="snappie-error">{err.message}</span> <button className="underline ml-1" onClick={() => openAssistant("Snappie AI isn't responding")}>Ask ResolveIQ</button></ErrorNote>}
          <form className="flex gap-2" onSubmit={e => { e.preventDefault(); void send(draft); }}>
            <input className={field} placeholder="Ask Snappie…" value={draft} onChange={e => setDraft(e.target.value)} maxLength={2000} aria-label="Message Snappie" />
            <Button type="submit" size="icon" disabled={busy || !draft.trim()} aria-label="Send"><Send size={18} /></Button>
          </form>
        </div>
      </Card>
    </Page>
  );
}
