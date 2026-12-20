# Architecture: before and after the multi-agent upgrade

Legend used in this document and in [STATUS.md](STATUS.md):
**Built + tested** = exercised by an automated test or the real-browser run. **Built, not verified** = code exists, could not be verified (needs credentials/hardware). **Deferred** = deliberately not built. **Simulated** = demo data, labelled as such in the UI.

## 1. Before (Phases 1–8, unchanged and still working)

```
 Student (React)                                   Agent console (React)
      │  chat / voice / call                            │ queue, context, call, tickets, KB, analytics
      ▼                                                 ▼
 ┌───────────────────────────── FastAPI /api/v1 ─────────────────────────────┐
 │ auth · conversations · escalations · agent · calls · tickets · kb · voice  │
 │                                                                            │
 │ orchestrator.handle_turn                                                   │
 │   intent rules → troubleshooting LEDGER (never repeat a failed step)       │
 │   RAG: embeddinggemma 768-d → pgvector HNSW + FTS → RRF → min-similarity   │
 │   LLM answer (Gemma via Ollama) → grounding validator → extractive fallback│
 │   escalation: ticket + rule-built summary + n8n webhook → agent → LiveKit  │
 └────────────────────────────────────────────────────────────────────────────┘
      │ Neon Postgres + pgvector        │ Sarvam STT/TTS      │ LiveKit      │ n8n
```
The student only got help **after typing a message**. Nothing watched the product, nothing could look at the student's page, and the only "action" was handing over to a human.

## 2. After

```
 ┌──────────── Demo website (React, Techsnap-inspired, SIMULATED content) ────────────┐
 │ Home · Courses · Lesson player · Roadmaps · Compiler · Mock interview · Prep       │
 │ Mock tests · Resume + ATS · Snappie AI · Events · Jobs · Community · Dashboard     │
 │                                                                                    │
 │  monitor.ts (consent-gated, fixed vocabulary, no content/keystrokes/cookies)       │
 │  Floating ResolveIQ assistant: page-aware chat · model picker · incident cards     │
 └─────────┬─────────────────────────────────────────────┬────────────────────────────┘
           │ POST /telemetry/events (traceparent)         │ chat (+ page_context)
           ▼                                              ▼
   ┌── monitoring ───────────────┐            ┌── orchestrator.handle_turn (unchanged logic) ──┐
   │ sanitize → store → detector │            │ + page context in retrieval, + model selection │
   │ thresholds · dedupe · group │            └──────────────────┬─────────────────────────────┘
   │ transient vs persistent     │                               │
   │ sweeper (stuck jobs/tests)  │                    ┌──────────▼──────────┐
   └───────────┬─────────────────┘                    │  Model router       │
               │ Incident (status machine)            │ gemma-local (Ollama)│◄── never removed
               ▼                                      │ groq · gemini-flash │    explicit local choice
   ┌────────── Supervisor ────────────────────────┐   │ gemini-pro · open-  │    never leaves the machine
   │ Observe → Diagnose → Retrieve → Decide →     │   │ router · custom     │
   │ Check permissions → Act → Verify → Resolve   │   │ health · latency ·  │
   │                       or Escalate            │   │ validation · fallbk │
   └─┬────────┬────────┬────────┬────────┬────────┘   └─────────────────────┘
     │        │        │        │        │
 Context  Diagnostic Knowledge Browser  Resolution ── Verification ── Escalation
 (facts)  (rules +   (RAG,     (Play-   (plan →      (independent     (ticket + handover
          checks;    cites)    wright,  allowlisted  re-read, no       labelled VERIFIED /
          LLM =               read-    tools,       model)             INFERRED / ASSUMED)
          unverified)         only)    approval)
     │ all messages are typed Pydantic objects, stored in agent_runs / agent_messages
     ▼
 Tool registry: read_only · low_risk · approval_required · FORBIDDEN → tool_audit rows
 Human agent console: queue · context card (with incident evidence) · Incidents page · Developer Mode
```

## 3. What changed, by area

| Area | Before | After | Status |
|---|---|---|---|
| Entry point | Student types a message | Also: passive detection from browser + server signals, with consent | Built + tested |
| Page awareness | None | Every message carries `{feature, path}`; the assistant knows "Lesson player" | Built + tested (e2e) |
| Models | Gemma (assistant), Groq (live call) hard-wired | Router with 6 provider ids, health cache, latency stats, JSON-schema validation + 1 repair retry, disclosed fallback | Built + tested; Gemini/OpenRouter/custom **awaiting credentials** |
| Diagnosis | Rule-based intents | Typed `Diagnosis` from deterministic checks (DB state, playback authorisation, media file, DB connectivity, backend error spans, job/attempt state, model health) with `confirmed / probable / unverified / rejected` | Built + tested |
| Recovery | None | Allowlisted typed tools; approval for anything touching account state | Built + tested |
| Verification | None | Independent re-read; `verified / failed / inconclusive` | Built + tested |
| Browser | None | Playwright + installed Edge, consented, read-only, audited | Built + tested (real browser run) |
| Human handover | Chat summary + tried steps | + incident evidence, hypotheses, attempts, screenshot, agent trace | Built + tested |
| Testing | pytest + vitest | + Developer Mode: 11 controlled scenarios, measured, labelled SIMULATED | Built + tested |

## 4. New data (Alembic `face146a17a0`, applied to Neon)

| Table | Purpose |
|---|---|
| `user_items` | Saved jobs, event registrations, roadmap follows, lesson/prep progress |
| `community_posts`, `post_likes` | Student community |
| `test_attempts` | Mock-test attempts (`in_progress → submitting → submitted/failed`), `simulated` flag |
| `resume_jobs` | Background resume generation (`queued → processing → done/failed`), `simulated` flag |
| `telemetry_events` | Sanitised events; `mode` = `production` or `developer`; `trace_id` |
| `incidents` | Fingerprint, kind, status machine, confidence, scope, hypotheses, evidence, actions, attempts, resolution, `mode`, `scenario` |
| `agent_runs`, `agent_messages` | One run per phase; every typed inter-agent message |
| `tool_audit` | Every tool call: permission, status, actor, duration, output, `mode` |
| `browser_sessions` | Owner, expiry, consent time, status, evidence, screenshot path |
| `users` + `model_pref`, `diagnostics_consent` (default **false**) | Per-student model choice and monitoring consent |

No existing table was altered except those two `users` columns. No endpoint was duplicated: new routers are `/assistant`, `/platform`, `/telemetry`, `/incidents`, `/dev`.

## 5. Where things live

| Concern | Files |
|---|---|
| Model router | `backend/app/llm/router.py` (+ `client.py` compatibility wrapper) |
| Detection | `backend/app/monitoring/{sanitize,ingest,detector,incidents,backend,otel,sentry}.py` |
| Agents | `backend/app/agents/{schemas,bus,tools,checks,diagnostic,specialists,supervisor}.py` |
| Browser Agent | `backend/app/browser/agent.py` |
| Developer Mode | `backend/app/devmode/scenarios.py`, `backend/app/api/v1/dev.py` |
| Demo platform | `backend/app/platform/*`, `backend/app/api/v1/{platform,learn_tools}.py` |
| Website | `frontend/src/features/site/*`, `frontend/src/components/site/*` |
| Assistant | `frontend/src/features/assistant/*`, `frontend/src/lib/{monitor,api,usePageContext}.ts` |
| Console | `frontend/src/features/agent/{IncidentsPage,DevModePage,AgentDashboard}.tsx` |
| Browser e2e | `backend/scripts/e2e_playback.py` |

## 6. What is intentionally the same
LiveKit calls, Sarvam voice, Beyond Presence avatar preview, n8n webhooks, the troubleshooting ledger, RAG pipeline, grounding validation, ticketing, analytics and the DESIGN.md tokens were not rewritten. The new UI uses the same tokens (`#EE11BD` primary, `#3C0D57` secondary, Mona Sans, the 350/1000/1200/1400 breakpoints).
