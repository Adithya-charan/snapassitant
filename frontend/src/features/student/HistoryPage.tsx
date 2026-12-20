import { History, MessageCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Card, EmptyState, ErrorNote, Spinner } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import type { ConversationSummary } from "@/lib/types";

const tone = (s: string) => (s === "resolved" ? "success" : s === "escalated" ? "primary" : "warning") as "success" | "primary" | "warning";

export function HistoryPage() {
  const [rows, setRows] = useState<ConversationSummary[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api<ConversationSummary[]>("/conversations").then(setRows).catch(e => setErr(e instanceof ApiError ? e.message : "Couldn't load history.")); }, []);
  return (
    <div className="h-full overflow-y-auto p-6">
      <h1 className="text-2xl font-bold mb-4">Conversation history</h1>
      {err && <ErrorNote>{err}</ErrorNote>}
      {!rows && !err && <Spinner />}
      {rows?.length === 0 && <Card><EmptyState icon={<History size={32} />} title="No conversations yet" body="Your past conversations with support show up here, with what was tried and how each one ended." /></Card>}
      <div className="grid gap-gutter max-w-3xl">
        {rows?.filter(c => c.preview).map(c => (
          <Link key={c.id} to={`/student?c=${c.id}`} className="block">
            <Card className="p-4 hover:bg-surface-high transition-colors duration-base">
              <div className="flex items-start gap-3">
                <MessageCircle size={18} className="mt-1 text-primary shrink-0" />
                <div className="min-w-0 mr-auto">
                  <div className="font-bold truncate">{c.issue?.title ?? c.preview}</div>
                  <div className="text-sm text-on-surface-variant">{c.last_message_at ? new Date(c.last_message_at).toLocaleString() : ""}{c.issue?.attempts.length ? ` · ${c.issue.attempts.length} steps tried` : ""}</div>
                </div>
                <Badge tone={tone(c.issue?.status ?? c.status)}>{(c.issue?.status ?? c.status).replace("_", " ")}</Badge>
              </div>
            </Card>
          </Link>
        ))}
      </div>
    </div>
  );
}
