import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge, ErrorNote } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Provider } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const TONE = { available: "success", unavailable: "danger", model_missing: "warning", not_configured: "warning" } as const;
const LABEL = { available: "Available", unavailable: "Unavailable", model_missing: "Model not downloaded", not_configured: "Awaiting credentials" } as const;

/** Model picker. Gemma (local, via Ollama) is always listed; unconfigured cloud models are shown but cannot be selected. */
export function ModelSelect({ compact = false }: { compact?: boolean }) {
  const { user, patchUser } = useAuth();
  const { data, error, loading, reload } = useApi<{ providers: Provider[]; model: string | null; default_model: string }>("/assistant/models");
  const [err, setErr] = useState<string | null>(null); const [test, setTest] = useState<Record<string, string>>({}); const [busy, setBusy] = useState<string | null>(null);
  const selected = user?.model_pref ?? "";
  async function choose(id: string) {
    setErr(null);
    try { await api("/assistant/settings", { method: "PUT", body: JSON.stringify({ model: id || null, set_model: true }) }); patchUser({ model_pref: id || null }); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Couldn't change the model."); }
  }
  async function probe(id: string) {
    setBusy(id);
    try { const r = await api<{ ok: boolean; latency_ms?: number; detail?: string; reply?: string }>(`/assistant/models/${id}/test`, { method: "POST" }, { timeoutMs: 120000 });
      setTest(t => ({ ...t, [id]: r.ok ? `Replied in ${r.latency_ms} ms` : `Failed: ${r.detail ?? "no reply"}` })); }
    catch (e) { setTest(t => ({ ...t, [id]: e instanceof ApiError ? e.message : "Test failed" })); } finally { setBusy(null); }
  }
  if (loading) return <div className="text-sm text-on-surface-variant">Loading models…</div>;
  if (error || !data) return <ErrorNote>{error?.message ?? "Couldn't load models."}</ErrorNote>;
  const def = data.providers.find(p => p.id === data.default_model);
  return (
    <div className="grid gap-2" data-testid="model-select">
      <div className="flex items-center gap-2">
        <label htmlFor={compact ? "model-c" : "model"} className="text-sm font-semibold">AI model</label>
        <button className="ml-auto text-on-surface-variant hover:text-on-surface" onClick={() => void reload()} aria-label="Refresh model status" title="Refresh status"><RefreshCw size={14} /></button>
      </div>
      <select id={compact ? "model-c" : "model"} value={selected} onChange={e => choose(e.target.value)} className="h-11 rounded-sm bg-surface-high border border-outline-strong px-3 text-[15px] font-semibold">
        <option value="">Default ({def?.label ?? data.default_model})</option>
        {data.providers.map(p => <option key={p.id} value={p.id} disabled={!p.configured}>{p.label}{p.local ? " · local" : ""}{!p.configured ? " · awaiting credentials" : p.status === "unavailable" ? " · unavailable" : ""}</option>)}
      </select>
      {!compact && <ul className="grid gap-2 mt-1">{data.providers.map(p => (
        <li key={p.id} className="flex flex-wrap items-center gap-2 text-sm rounded-sm border border-outline px-3 py-2">
          <span className="font-semibold">{p.label}</span><span className="text-on-surface-muted">{p.model ?? "no model set"}</span><Badge tone={TONE[p.status] ?? "neutral"}>{LABEL[p.status] ?? p.status}</Badge>{p.local && <Badge>Runs on this computer</Badge>}{p.vision && <Badge>Understands images</Badge>}
          {p.latency_ms ? <span className="text-on-surface-muted">{p.latency_ms} ms</span> : null}
          {p.configured && <Button size="sm" variant="ghost" className="ml-auto" disabled={busy === p.id} onClick={() => probe(p.id)}>{busy === p.id ? "Testing…" : "Test"}</Button>}
          {test[p.id] && <span className="w-full text-on-surface-variant">{test[p.id]}</span>}
          {p.detail && p.status !== "available" && <span className="w-full text-on-surface-muted">{p.detail}</span>}
        </li>))}</ul>}
      {selected && !compact && <p className="text-xs text-on-surface-muted">You chose a specific model. If it is unavailable the assistant will tell you instead of silently switching{selected === "gemma-local" ? ", and your messages are never sent to a cloud model" : ""}.</p>}
      {err && <ErrorNote>{err}</ErrorNote>}
    </div>
  );
}
