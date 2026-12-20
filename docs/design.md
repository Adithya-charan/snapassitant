# ResolveIQ — Techsnap Context-Aware AI Customer Support

Status: **Original plan, approved and implemented. See "As built" below for where reality differs from this plan; [STATUS.md](STATUS.md) lists what is verified and what is not.**

### As built — deviations from the plan below
| Plan said | As built | Why |
|---|---|---|
| Embeddings `bge-m3`, 1024-d | `embeddinggemma` via Ollama, **768-d** | Runs locally with the same Ollama as the assistant; eval recall@5 = 0.97 on 48 questions. |
| Avatar: Tavus | **Beyond Presence** (optional) | Your choice. Session creation + avatar joining a LiveKit room verified; lip-sync of AI replies is **not** wired. |
| Agent realtime via FastAPI WebSocket | **HTTP polling** (agent queue 2.5 s, student escalation status 2.5 s, heartbeat 20 s) | Simpler to make reliable and to test; accept is atomic in SQL so polling cannot double-assign. WebSocket remains a drop-in upgrade. |
| Escalation summary written by the LLM | **Rule-built from structured state** (`generated_by_model="rules"`) | `gemma3:1b` is too weak to trust with a hand-off brief; rules can't invent facts. |
| One LLM | **Two roles**: main assistant = Gemma (Ollama); AI-voice turns = Groq `openai/gpt-oss-120b` | Your decision. Both go through the same retrieval and grounding checks. |
| Local Postgres in Docker | **Neon** (PostgreSQL 18, pgvector 0.8) | Docker Desktop would not start on this machine. |
| Sarvam names from docs | `saaras:v3` (STT, `mode=transcribe`), `bulbul:v3` (TTS, speaker `shubh`), verified live in en-IN/hi-IN/te-IN | `saarika:v2.5` still works but is legacy; `bulbul:v2` is rejected as deprecated. |

---
Visual source of truth: [`DESIGN.md`](../DESIGN.md) (Techsnap tokens, copied verbatim into the project).
Challenge: Techsnap Challenge 08 — "Resolve User Issues Before They Become Support Tickets."

> The project folder was empty (`F:\PROJECTS\snapassistant`), so there was no existing code to integrate. DESIGN.md was only in the chat, so I saved it to disk first.

---

## 0. Things to confirm before I build (read this first)

| # | Item | Why it matters | My default if you don't answer |
|---|---|---|---|
| 1 | **Gemma on Groq model ID** | My web check did *not* find a current Gemma entry on Groq's model list; `gemma2-9b-it` is deprecated and `gemma-7b-it` removed. Groq's catalogue changes often. | At startup, backend calls `GET https://api.groq.com/openai/v1/models`, filters for `gemma`, and fails loudly with a clear message if none exist. Model ID lives in `.env` (`LLM_MODEL`). If Groq has no Gemma, **Ollama + Gemma is the primary path**, and Groq serves a non-Gemma fallback (clearly labelled). |
| 2 | Groq has **no embeddings endpoint** | Embeddings must come from elsewhere. | Local `BAAI/bge-m3` (see §6). |
| 3 | Docker Desktop available? | Needed for Postgres+pgvector (+ optional n8n, LiveKit) on Windows. | Assume yes. |
| 4 | LiveKit: Cloud or self-hosted? | Cloud free tier is fastest. | LiveKit Cloud. You provide URL/key/secret. |
| 5 | Real Techsnap account/payment data? | Course access & payment status must come from authorised backend data, not the LLM. | A clearly-labelled **simulated** `PlatformAdapter` with seed students/payments. Swap for real API later. |
| 6 | Tavus / Sarvam / n8n credentials | Cannot be tested without them. | Built behind interfaces, marked **AWAITING CREDENTIALS**, never claimed as tested. |
| 7 | Mona Sans font | Not on Google Fonts as of my knowledge; it is open source (GitHub). | Self-host from `@fontsource`/GitHub release if available, else flag. Don't substitute silently. |
| 8 | Agent seeding | Need at least 2 agent logins to demo calling (student + agent in two browsers). | Seed `agent1@…`, `agent2@…` with dev passwords from `.env`. |
| 9 | Scope of "Support Analytics" | Listed in §3 of brief but not in the core tasks. | Included as a read-only dashboard (recurring issues, KB gaps). |

---

## 1. Understanding of Challenge 08

Support today is slow, repetitive and expensive; naive chatbots answer from model memory, forget context and cannot tell when they're wrong. The system must:

1. Understand the issue from natural language + prior turns.
2. Answer **only** from an approved knowledge base (KB), with sources.
3. Hold context so users never repeat themselves.
4. Know when it doesn't know — and say so / escalate.
5. Hand off to a human **with full context**.
6. Surface recurring issues so the KB improves.

**The special twist** (frustrated user, steps already tried) is the heart of the demo: the assistant must keep a *structured* record of attempted steps, never re-suggest a failed one, acknowledge them, and give one clear next step.

**Success question:** "Can it resolve common issues reliably while knowing when a human must step in?" → we therefore measure *both* resolution quality and escalation correctness (see §17).

## 2. ResolveIQ product

An embeddable support module (React widget + standalone pages) for Techsnap, not an LMS.

**Surfaces**
1. Student AI Support Assistant (chat, voice, optional avatar, sources, status, Talk to Human).
2. Human Agent Dashboard (queue, incoming-call modal, context panel, tickets, notes).
3. Voice/Video Calling Interface (LiveKit; AI Voice mode vs Human Call mode are separate).
4. Conversation History.
5. Support Ticket Management.
6. Support Analytics.

**Product principle:** *Users should not have to explain the same problem twice.*

## 3. Applying DESIGN.md

| DESIGN.md element | Application in ResolveIQ |
|---|---|
| `#000000` page, `#030318` raised, `#160D29` cards, `#1A1A1A` hover/borders | App shell = black; side nav/rails = `#030318`; chat bubbles (assistant), ticket cards, context panels = `#160D29`; hover/pressed + 1px borders = `#1A1A1A` |
| Text 3 levels `#FFF / #E5E7EB / #6B7280` | Primary text, secondary, metadata only. **`#6B7280` never for body text** (4.34:1) — timestamps/labels ≥14px only |
| `#EE11BD` primary | Send, Accept call, Talk to Human, key status — *not* large backgrounds or body text |
| `#3C0D57` secondary | Student chat bubble fill, selected nav item, AI-summary panel accent |
| Mona Sans only | Tailwind `fontFamily.sans`; no other families (Lora is not used) |
| Type scale | Display 64 / lg 48 are for landing-style pages → **not used**. App uses scaled-down use of tokens: page titles `headline-sm-mobile` (24px/700), body `18px/500` for chat, `label-md` 15/700 buttons, `label-sm` 14/600 badges, `body-sm` 12 for metadata. Tight `-0.025em` tracking on headings. `caption` (8px) is **not used** (accessibility) |
| Radii | Panels/cards/bubbles 18px; inputs/small chips 14px; large modals 20px; buttons 10px; tertiary buttons pill; hero-style cards 32px only for the call stage |
| Spacing | 4/8/10/24/64 scale; 10px gutters; 24px page margin |
| Buttons | primary (pink, 56px / compact 44px in dense UIs), secondary (white on black), tertiary (pill `#E5E7EB`), ghost. Compact heights in dense agent UI are a documented deviation; touch targets stay ≥44px |
| Shadows | The three recipes from DESIGN.md as `shadow-ts-sm/ts-md/ts-pink` tokens |
| Motion | 150/200/300ms, `cubic-bezier(0.4,0,0.2,1)` and `(0.22,1,0.36,1)`; **nothing > 0.5s**; Framer Motion wrapped to respect `prefers-reduced-motion` |
| Breakpoints | 350 / 1000 / 1200 (+ larger) → mobile ≤1000 single column; ≥1200 three-pane agent layout |

**Declared deviations (so nothing is silent):** status colours (success/warn/error) are not in DESIGN.md. I'll add a minimal semantic set (green `#22C55E`, amber `#F59E0B`, red `#EF4444` as *small* indicators only) and flag them as extensions, never as new brand colours. Any DESIGN.md don't (e.g. 8px caption, `#6B7280` body) is respected.

All tokens live in `frontend/src/styles/tokens.css` + `tailwind.config.ts`, generated by hand from DESIGN.md front-matter, with a test that asserts the hex values match.

---

## 4. Requirement → feature map

| Official requirement / problem | Feature | Component |
|---|---|---|
| Real-time assistance | Streaming chat (SSE), voice mode | `ChatPanel`, `/conversations/{id}/messages` |
| Resolve common issues | RAG + troubleshooting playbooks | `rag/`, `troubleshooting/` |
| Accurate KB retrieval | pgvector + keyword hybrid, threshold, grounding validator | `rag/retriever.py`, `grounding.py` |
| Context across follow-ups | Issue state + rolling summary + query rewriting | `memory/` |
| Understand NL + context (P1) | Intent classifier + issue identifier + coreference rewrite | `orchestrator/` |
| Approved KB only (P2) | Sources shown; answer composed from retrieved chunks only | `SourceCard` |
| No repeats (P3) | Structured `TroubleshootingAttempt` table; failed-step detector; candidate filtering | `memory/steps.py` |
| Recognise uncertainty (P4) | Retrieval-score gate + grounding check + deterministic escalation rules (no LLM "confidence") | `decision.py` |
| Human transfer with context (P5) | Escalation record + AI summary + attempts + transcript → agent panel | `escalation/` |
| Recurring issues → KB improvement (P6) | Analytics: top categories, unanswered queries, low-grounding answers, "KB gap" list; n8n weekly report | `analytics/` |
| Conversational interface | Student Assistant | frontend |
| Suggested troubleshooting steps | Step cards w/ "Worked / Didn't work / Skip" buttons (also parsed from text) | `StepCard` |
| Human escalation | Talk to Human + intent detection | `escalation/` |
| Summary and status | `ConversationSummary` + status chip | `StatusChip` |
| **Twist** | Frustration detection + attempts ledger + "I won't ask you to repeat X" | `memory/`, prompt contract |

---

## 5. Technology architecture (finalised)

```
Techsnap site ─▶ <ResolveIQ widget/> ─▶ React (Vite+TS+Tailwind+shadcn+Framer)
                                           │  REST + SSE + WebSocket
                                           ▼
                                      FastAPI (Pydantic, SQLAlchemy 2, Alembic)
                                           │
     ┌───────────────┬──────────────┬──────┴───────┬──────────────┬────────────┐
 Orchestrator    Escalation/     LiveKit svc    Voice svc       n8n client    Auth/RBAC
 (pipeline)      Tickets/Agents  (rooms,tokens, (Sarvam STT/TTS) (webhooks out) (JWT)
     │                              webhooks)
 ┌───┴────────┬────────────┐
LLMProvider  Memory       RAG
(Groq|Ollama) (state)     (embed+pgvector)
                              │
                    PostgreSQL 16 + pgvector
```

**Key decisions**

| Decision | Choice | Reason |
|---|---|---|
| Python | 3.11/3.12, `uv` or venv | Windows-friendly |
| LLM abstraction | `LLMProvider` protocol: `GroqProvider`, `OllamaProvider`; both speak OpenAI-compatible `/chat/completions` (Groq: `api.groq.com/openai/v1`; Ollama: `localhost:11434/v1`) → one `httpx` client, two base URLs | Minimal code, swappable by `.env` |
| Structured output | Gemma has no guaranteed JSON-mode/tool-calling on every host → prompt for JSON, parse with Pydantic, **one repair retry**, then deterministic fallback | Don't depend on unverified features |
| Embeddings | `BAAI/bge-m3` (1024-d, multilingual incl. Hindi/Telugu) via `sentence-transformers`; optional Ollama `bge-m3`. Behind `EmbeddingProvider`; dimension stored in config, mismatch refused | Independent of Gemma; Indic coverage |
| Vector store | pgvector, HNSW index (cosine) + `tsvector` GIN for hybrid | One DB |
| Hybrid retrieval | vector top-20 + BM25-ish FTS top-20 → Reciprocal Rank Fusion → top-5 → optional cross-encoder rerank (`bge-reranker-v2-m3`, off by default) | Better on exact terms ("UPI", "certificate ID") |
| Realtime to agents | **FastAPI WebSocket** (`/ws/agent`), not n8n | Core logic stays in FastAPI |
| Live chat during human call | LiveKit data channel / text via DB + WS | Same room |
| Auth | JWT access (15 min) + refresh (httpOnly cookie), `argon2-cffi`, roles `student/agent/admin` | Per brief |
| Rate limiting | `slowapi` (per IP/user), stricter on `/messages`, `/auth` | |
| Migrations | Alembic | |
| Tests | pytest, pytest-asyncio, httpx; Vitest + Playwright for UI; `eval/` harness for RAG | |
| Dev infra | `docker-compose.yml`: postgres (pgvector image), optional n8n, optional livekit-server | |

**Not adding:** Redis, Celery, Kafka, LangChain/LlamaIndex (hand-rolled pipeline is small and more debuggable; background jobs via FastAPI `BackgroundTasks`/`asyncio`).

---

## 6. RAG pipeline

**Ingestion** (`POST /kb/documents`, CLI `python -m app.rag.ingest ./kb`)
1. Parse: `.md`/`.txt` native; `.pdf` via `pypdf` (fallback `pdfminer.six`); `.html` via `selectolax`/`bs4`; `.docx` via `python-docx`. Unsupported/empty-text PDFs → rejected with message (no OCR in v1).
2. Clean: normalise unicode/whitespace, strip nav boilerplate, keep headings.
3. Chunk: **structure-aware** — split on Markdown headings, then to ~350–500 tokens with ~60 overlap; keep `heading_path` (e.g. "Course Access > Payment done but no access") and prepend it to chunk text for embedding. Troubleshooting docs get one chunk per procedure step-group so steps have stable IDs.
4. Metadata: `category`, `doc_version`, `language`, `source_uri`, `step_id` (when a chunk is a playbook step), `content_hash` (skip unchanged on re-ingest).
5. Embed in batches; store.

**Retrieval** (per turn)
1. **Query rewrite**: standalone query from latest message + issue state (so "it still doesn't work" → "course not opening after payment, relogin failed").
2. Filter by category when the classifier is confident (soft boost, not hard filter).
3. Hybrid search → RRF → top-5.
4. **Context filtering**: drop chunks below calibrated similarity threshold (calibrated on the eval set, not guessed); drop chunks whose `step_id` is in the failed-steps list; dedupe.
5. If nothing survives → `INSUFFICIENT_CONTEXT` (never call LLM to "make something up").

**Generation & grounding**
- Prompt: system rules + numbered context chunks `[1]..[n]` + issue state + attempts ledger. Instruction: answer only from the chunks, cite `[n]`, say "I don't have that information" otherwise.
- **Grounding validation (post-hoc, mostly deterministic):** every claim sentence must carry a citation; cited IDs must exist; numbers/policy terms (₹ amounts, days, "refund", "within N hours") in the answer must appear in the cited chunks (regex/lexical check); optional second Gemma "entailment" pass as an *additional* signal, never sole proof. Failure → regenerate once with stricter prompt → else clarify/escalate.
- We do **not** claim retrieval guarantees correctness; UI says "Based on Techsnap Help Center articles" and always links sources.

**Sample KB** (≈12 realistic, *fictional placeholder* docs under `knowledge_base/`, each labelled `SAMPLE – replace with official Techsnap content`): login/auth, account verification, course access, enrollment, payments, subscriptions, certificates, profile, technical issues, FAQs, troubleshooting playbooks (multi-step with IDs), support policies (refunds, SLAs, working hours). Policies in the sample KB are invented and flagged as such so they can't be mistaken for real Techsnap policy.

## 7. Gemma + Groq + Ollama

**Decision (user, 2026-12-20): two LLM roles.**
- **Main assistant = Gemma via Ollama** (`LLM_PROVIDER=ollama`): classification, grounded answers, summaries, escalation briefs. Groq's live model list has no Gemma, so Gemma is local-only.
- **Voice path = Groq `openai/gpt-oss-120b`** (`REALTIME_LLM_*`): low-latency replies in LiveKit AI-voice sessions. It gets the same retrieved KB chunks, issue state and failed-steps ledger from the orchestrator, and the same grounding validator checks its output. Human-call rooms contain no AI.
- Avatar provider is **Beyond Presence** (replaces Tavus).

- `.env`: `LLM_PROVIDER=groq|ollama`, `LLM_MODEL`, `GROQ_API_KEY`, `OLLAMA_BASE_URL`.
- Exactly one provider active; the other needs no config.
- **Startup model verification**: Groq → list models, assert `LLM_MODEL` exists; Ollama → `/api/tags`, assert pulled (else print `ollama pull <model>`). `/health/llm` exposes result.
- Gemma specifics: Gemma chat templates have no separate system role on some hosts → provider folds system text into the first user turn when needed; set low temperature (0.2) for support answers, 0 for classification.
- Three LLM roles with separate prompts: `classify` (intent+issue+frustration → JSON), `answer` (grounded), `summarise` (conversation summary / escalation brief).
- Timeouts, retries with backoff, 429 handling; on failure the user gets a graceful message and escalation option, never a stack trace.
- Gemma's multilingual quality in Telugu is unverified → Telugu flow evaluated explicitly in tests; reported honestly.

## 8. Conversation memory & failed-step detection

**Layers**
1. **Messages** (full transcript).
2. **Issue state** (structured, per conversation): `issue_id, category, title, status, facts{payment_confirmed, course_id, device, error_text…}, frustration_level, language`.
3. **Troubleshooting ledger**: `TroubleshootingAttempt(issue_id, step_id, step_text, suggested_at, outcome ∈ {suggested, failed, succeeded, skipped, unknown}, evidence_message_id, source_chunk_id)`.
4. **Rolling summary** (regenerated every N turns / on escalation).

**Failed-step detection**
- Trigger: user message following a suggested step, or any message containing prior-attempt language.
- Deterministic first pass: multilingual regex/lexicon (EN/HI/TE + romanised Hinglish/Tanglish): "already tried", "didn't work", "same problem", "nothing changed", "did that yesterday", "still not", "doesn't help", etc. → marks the **most recent suggested step** as `failed`.
- LLM extraction pass (JSON): "which steps does the user say they already tried?" maps free text ("logged out and in twice") to ledger step IDs via embedding similarity to known steps; unmatched ones saved as `user_reported` attempts with raw text.
- Pre-emptive: user *volunteering* tried steps ("I already tried logging out and in") are recorded **before** any suggestion → assistant acknowledges them (twist).
- Success detection: "that worked / fixed / thanks, working now" → `succeeded`, issue → `resolved_pending_confirm`; assistant asks one confirm.
- **Candidate filtering is code, not prompt**: retrieval removes chunks/steps with failed or user-reported IDs; the prompt also lists them as "do not suggest", and a post-check rejects any answer whose step similarity to a failed step exceeds threshold.
- Next step selection: playbook order → next unattempted step; if playbook exhausted → escalate (with ledger).
- Frustration signals (caps, "ridiculous", repeated failures, ≥2 failed steps) → shorter answers, empathy line, lower escalation threshold, offer human proactively.

## 9. Orchestration & decision rules

Pipeline (each stage a pure function/class, individually testable):

1. **validate** (length, encoding, injection patterns stripped from KB-chunk side; user text treated as data)
2. **detect language** (script heuristics + `langdetect`; Sarvam hint if voice)
3. **classify intent** → `{question, step_feedback, human_request, smalltalk, account_action, sensitive, out_of_scope}`; human-request is **regex+lexicon first** (EN/HI/TE variants from the brief) so it works even if the LLM is down
4. **load context** (issue state, ledger, summary, last k messages)
5. **identify/update issue**
6. **retrieve** (§6)
7. **generate**
8. **grounding validate**
9. **update ledger/state**
10. **decide**: `ANSWER | CLARIFY | ESCALATE | RESOLVED`

**Deterministic policy (no LLM authority):**
- Payment status, refunds, verification, subscription changes, permissions → only via `PlatformAdapter` (authorised backend data); the LLM may *explain* the returned result, never decide it. Refund approval is **always** human.
- **Escalate if:** explicit human request; sensitive category (refund/chargeback, account takeover, legal, harassment, data deletion); no relevant KB; grounding failed twice; needs account-level verification not available via adapter; ≥3 failed steps (configurable) or playbook exhausted; explicit repeated frustration after failed steps; system error.
- No LLM "confidence score" is used as a gate.

## 10. Human escalation & LiveKit calling

**Flow**
1. Student: "I want to talk to a human" (or button) → intent detected.
2. FastAPI creates `Escalation` (+ `SupportTicket` if none), generates `ConversationSummary` (issue, facts, tried steps, escalation reason), status `pending`.
3. FastAPI checks `AgentAvailability` (status=available, within capacity, heartbeat < 60s).
4. FastAPI POSTs signed webhook to n8n (`escalation.created`) → n8n notifies team (email/Slack/WhatsApp as configured). n8n failure never blocks the flow.
5. Available agents get `incoming_call` over WebSocket → modal with student name, category, summary, reason, tried steps; ring timeout 45s then offered to next agent.
6. **Accept** (atomic `UPDATE … WHERE status='pending'` to prevent double-accept) → backend creates LiveKit room `resolveiq-{call_id}` (server API), mints **short-lived JWT access tokens** (student: publish/subscribe own tracks; agent: same + room admin ability scoped to this room), identity = `student:{id}` / `agent:{id}`.
7. Student's UI receives `call_accepted` (WS) with token; both join via `livekit-client`. Audio default, video toggle.
8. Agent panel shows full transcript, summary, ledger, KB sources — before and during the call.
9. End call → `Call` row closed (duration), room deleted via API, agent adds resolution notes, ticket status updated, optional student feedback.
10. LiveKit webhooks (`participant_joined/left`, `room_finished`) verified by signature → authoritative call lifecycle (not the UI).

**No agent available / rejected / timeout:** offer (a) callback request (phone/time slot) → ticket + n8n callback workflow, (b) leave a ticket with summary, (c) keep chatting with AI. Max wait displayed; never indefinite.

**Two separate modes:** *AI Voice* = mic → Sarvam STT → orchestrator → Sarvam TTS (no LiveKit needed; optional LiveKit later). *Human Call* = LiveKit only, no AI in the audio path. UI labels and colours differ; the avatar/AI is never shown in the human call.

**Honesty note:** real calling can only be verified with LiveKit credentials and two browser sessions; until then it's marked untested.

## 11. Sarvam, Beyond Presence (was Tavus), n8n

- **Sarvam** (`SARVAM_API_KEY`): STT (Saarika/Saaras family) and TTS (Bulbul family) via REST. Model names change between versions (docs currently show newer Bulbul/Saaras variants) → names are env-configured and verified against Sarvam docs at implementation time. Languages: `en-IN`, `hi-IN`, `te-IN`. Flow: browser records (MediaRecorder, WAV/WebM → converted if required) → `POST /voice/transcribe` → text enters same orchestrator as typed chat (same conversation) → reply text → `POST /voice/speak` → audio. Transcript confidence low → assistant asks to repeat/confirm. Text-only fallback when key absent (mic button disabled with explanation).
- **Tavus** (optional, `TAVUS_API_KEY`, persona/replica IDs): `AvatarProvider` interface; "Video assistant" tab creates a Tavus conversation and embeds its URL. Caveat to resolve in implementation: Tavus runs its own conversation loop, so grounding requires routing its LLM calls to *our* endpoint (custom LLM, OpenAI-compatible `/chat/completions` facade over the orchestrator) or feeding context via conversational context — I'll verify the current API then choose. If unavailable, UI hides the tab. Clearly labelled "AI assistant" with a distinct frame vs the real-agent call.
- **n8n** (`N8N_WEBHOOK_BASE`, HMAC secret): outbound webhooks only: `escalation.created`, `callback.requested`, `ticket.created/updated`, `followup.due`, plus a scheduled n8n workflow calling `GET /analytics/recurring-issues` for the weekly report. n8n never touches LLM, memory or state; ships `n8n/workflows/*.json` exports. Delivery logged in `webhook_deliveries` with retries.

---

## 12. Database (PostgreSQL 16 + pgvector)

Key tables (all `id UUID PK`, `created_at`, `updated_at`):

- `users` (email unique, password_hash, role, name, language_pref, techsnap_student_ref)
- `agents` (user_id FK unique, display_name, skills[], max_concurrent)
- `agent_availability` (agent_id FK, status enum[available,busy,away,offline], last_heartbeat, updated_at)
- `conversations` (student_id FK, status, language, channel[text,voice,avatar], current_issue_id, started_at, last_message_at) — idx (student_id,last_message_at)
- `messages` (conversation_id FK, role[student,assistant,agent,system], content, lang, modality[text,voice], sources JSONB, meta JSONB) — idx (conversation_id,created_at)
- `issues` (conversation_id FK, student_id FK, category, title, status[open,troubleshooting,resolved,escalated], facts JSONB, frustration_level, resolved_at)
- `troubleshooting_attempts` (issue_id FK, step_id, step_text, outcome enum, source_chunk_id FK null, evidence_message_id FK null, user_reported bool) — unique(issue_id, step_id)
- `knowledge_documents` (title, category, source_uri, version, language, content_hash unique, status, is_sample bool)
- `knowledge_chunks` (document_id FK, ordinal, heading_path, text, step_id null, token_count, `embedding vector(1024)`, `tsv tsvector`) — HNSW (vector_cosine_ops), GIN(tsv), idx(document_id)
- `support_tickets` (student_id, conversation_id, issue_id, category, priority, status[open,in_progress,waiting_student,resolved,closed], assigned_agent_id, resolution_notes, sla_due_at)
- `escalations` (conversation_id, ticket_id, reason enum, status[pending,accepted,rejected,expired,callback,cancelled], requested_at, accepted_by_agent_id, summary_id)
- `calls` (escalation_id, livekit_room, status[ringing,active,ended,missed,failed], video bool, started_at, ended_at, end_reason)
- `callback_requests` (escalation_id, phone, preferred_time, status)
- `conversation_summaries` (conversation_id, version, summary, tried_steps JSONB, escalation_reason, generated_by_model)
- `feedback` (conversation_id, call_id null, rating, resolved_bool, comment)
- `audit_log`, `webhook_deliveries`, `kb_gaps` (query, count, last_seen — unanswered/low-grounding queries for analytics)

FKs with sensible `ON DELETE` (cascade for messages/chunks; restrict for tickets). Sample platform data (`sim_students`, `sim_payments`, `sim_enrollments`) lives in separate `sim_*` tables, so it's obviously simulated.

## 13. API (FastAPI, `/api/v1`, Pydantic v2)

**Auth** `POST /auth/register` (student), `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /auth/me`; agent accounts are created by seed/admin only.
**Conversations** `POST /conversations`, `GET /conversations` (own), `GET /conversations/{id}`, `POST /conversations/{id}/messages` (SSE stream of tokens + final `{sources,status,decision}`), `GET /conversations/{id}/summary`, `POST /conversations/{id}/feedback`.
**Knowledge** `POST /kb/documents` (upload, admin), `POST /kb/documents/{id}/ingest`, `GET /kb/documents`, `POST /kb/search` (admin/agent debug), `GET /kb/chunks/{id}` (source view).
**Troubleshooting** `POST /issues`, `PATCH /issues/{id}`, `POST /issues/{id}/attempts`, `PATCH /attempts/{id}`, `GET /issues/{id}/attempts`.
**Escalation** `POST /escalations` (request human), `GET /escalations/availability`, `POST /escalations/{id}/accept|reject` (agent), `POST /escalations/{id}/callback`, `POST /escalations/{id}/cancel`.
**LiveKit** `POST /calls` (internal on accept), `GET /calls/{id}/token` (participant-checked), `POST /calls/{id}/end`, `GET /calls/{id}`, `POST /webhooks/livekit` (signature-verified).
**Agent** `GET /agent/queue`, `PUT /agent/availability`, `POST /agent/heartbeat`, `GET /agent/students/{id}/context`, `GET /agent/conversations/{id}`, `WS /ws/agent`, `WS /ws/student`.
**Tickets** `GET /tickets`, `GET /tickets/{id}`, `PATCH /tickets/{id}` (status, assignment), `POST /tickets/{id}/notes`.
**Voice** `POST /voice/transcribe`, `POST /voice/speak`, `GET /voice/languages`. **Avatar** `POST /avatar/session`.
**Analytics** `GET /analytics/overview`, `/recurring-issues`, `/kb-gaps`, `/escalation-reasons`.
**Ops** `GET /health`, `/health/llm`, `/health/integrations` (reports each integration as `ok | not_configured | untested`).

## 14. Security

- Argon2 passwords; JWT with short expiry; refresh in httpOnly+SameSite cookie; CORS allow-list.
- RBAC dependency per route; **object-level checks** (a student only reads own conversations; agents read only escalations assigned/available to them; ticket notes agent-only).
- LiveKit tokens: minted server-side only, 10-minute TTL, room-scoped, identity-bound; verify the caller is a participant of that call.
- Secrets only in `.env` (git-ignored); `.env.example` with placeholders; keys never sent to frontend; startup config validation redacts values in logs.
- Pydantic validation, upload size/type limits, filename sanitisation, PDF parsing in a size-limited path.
- Prompt-injection posture: KB and user text always in delimited data blocks; LLM output never executes actions; sensitive operations are code paths with their own authorisation.
- PII: logs redact emails/phones; transcripts retained per policy flag; analytics aggregated.
- `slowapi` rate limits; consistent error envelope with no stack traces.

## 15. Folder structure

```
snapassistant/
├─ DESIGN.md  design.md  README.md  docker-compose.yml  .env.example  .gitignore
├─ backend/
│  ├─ pyproject.toml  alembic.ini
│  ├─ app/
│  │  ├─ main.py  config.py  deps.py
│  │  ├─ core/ (security.py, rate_limit.py, errors.py, logging.py)
│  │  ├─ db/ (base.py, session.py, models/*.py)  migrations/
│  │  ├─ schemas/            # Pydantic
│  │  ├─ api/v1/ (auth, conversations, kb, issues, escalations, calls, agent, tickets, voice, avatar, analytics, health, ws)
│  │  ├─ llm/ (base.py, groq.py, ollama.py, prompts/, json_repair.py)
│  │  ├─ rag/ (parsers/, chunker.py, embeddings.py, ingest.py, retriever.py, grounding.py)
│  │  ├─ memory/ (state.py, ledger.py, failure_detect.py, summarizer.py, lexicon_{en,hi,te}.py)
│  │  ├─ orchestrator/ (pipeline.py, intent.py, decision.py, policy.py)
│  │  ├─ platform/ (adapter.py, simulated.py)       # authorised account data
│  │  ├─ escalation/ (service.py, availability.py, dispatcher.py)
│  │  ├─ integrations/ (livekit.py, sarvam.py, tavus.py, n8n.py)
│  │  └─ services/ (tickets.py, analytics.py)
│  ├─ scripts/ (seed.py, ingest_kb.py, verify_llm.py)
│  └─ tests/ (unit/, integration/, eval/{rag_eval.jsonl, run_eval.py})
├─ knowledge_base/ (*.md  SAMPLE docs)
├─ frontend/
│  ├─ package.json vite.config.ts tailwind.config.ts
│  └─ src/
│     ├─ styles/ (tokens.css, fonts.css)
│     ├─ components/ui/ (shadcn, restyled to tokens)
│     ├─ components/ (chat/, call/, tickets/, agent/, shared/)
│     ├─ features/ (student-assistant, agent-dashboard, call, history, tickets, analytics)
│     ├─ lib/ (api.ts, ws.ts, livekit.ts, i18n.ts, motion.ts)
│     ├─ widget/ (embed.tsx)      # ResolveIQ widget entry
│     └─ routes/
├─ n8n/workflows/*.json
└─ docs/ (SETUP.md, INTEGRATIONS.md, EVAL.md)
```

## 16. User journeys

1. **Locked-out-of-course (twist):** Student: "bought a course, can't access." → AI asks payment status; adapter confirms payment authoritative → student says "tried logout/login" → ledger records → AI says it won't repeat that and retrieves next step (cache/clear enrollment sync) → fails → next → playbook exhausted → offers human with summary.
2. **Direct human:** "I need a real person" → escalation → agent rings → accept → LiveKit call; agent already sees summary.
3. **No agent:** callback form + ticket + keep chatting.
4. **Voice in Telugu:** speak → Sarvam STT → grounded answer → Sarvam TTS.
5. **Agent:** go available → incoming modal → context → call → notes → resolve ticket.
6. **Support lead:** analytics → recurring "payment done, no access" → KB gap list.

## 17. Testing strategy

- **RAG eval set** (`tests/eval/rag_eval.jsonl`, ~60 questions: answerable, paraphrased, Hinglish/Telugu, out-of-KB, adversarial). Metrics: recall@5, MRR, answer groundedness rate, **correct-abstention rate** on out-of-KB, citation validity. Thresholds tuned on a dev split, reported on held-out.
- **Context tests:** coreference follow-ups, persistence across reload, voice+text same thread.
- **Troubleshooting tests:** phrase table (all brief variants + HI/TE) → failed; assert no repeated step across scripted 6-turn dialogs; pre-emptive tried-steps.
- **Escalation tests:** intent variants, unresolved triggers, sensitive categories, record + summary + n8n payload (mock server), double-accept race.
- **LiveKit tests:** unit (token claims/TTL/identity), integration vs real LiveKit (needs creds; skipped and *reported as skipped* otherwise), no-agent path, end-call.
- **E2E (Playwright, two browser contexts):** the 12-step journey in the brief. LLM-dependent steps run against real provider when configured, otherwise against a deterministic fake provider **labelled as such** in the output.
- **UI:** responsive snapshots 390/1000/1440, axe accessibility, reduced-motion, token-match test vs DESIGN.md.
- Final report states what was verified against real services versus mocks.

## 18. Roadmap & exit criteria

| Phase | Deliverable | Exit test |
|---|---|---|
| 1 Foundation | Repo, tokens, shells for student/agent UIs, FastAPI, Postgres+pgvector, auth, migrations | Login both roles, `/health`, UI matches tokens |
| 2 RAG | Ingest, hybrid retrieval, grounded answers, sources | RAG eval metrics reported |
| 3 AI intelligence | Groq/Ollama provider, intents, memory, failed-step, uncertainty | Context + troubleshooting tests pass |
| 4 Escalation | Human intent, escalation, summaries, tickets, availability, WS queue | Escalation tests pass |
| 5 LiveKit | Rooms, tokens, incoming call, join, end | Two-browser call (needs creds) |
| 6 n8n | Webhooks + workflows | Mock + real n8n delivery |
| 7 Voice/Avatar | Sarvam EN/HI/TE, Tavus (optional) | Needs creds; marked untested otherwise |
| 8 Hardening | Evals, responsive, errors, E2E demo, README | Full journey |

Each phase is tested before the next; earlier tests stay in CI so nothing regresses.

## 19. Risks

| Risk | Mitigation |
|---|---|
| Gemma not on Groq / ID changes | Runtime model check; Ollama path; env-configured ID |
| Gemma weak at strict JSON / Telugu | Pydantic + repair + deterministic fallbacks; Telugu eval; honest reporting |
| bge-m3 is ~2GB, slow on CPU | Lazy load, batch ingestion offline; lighter `multilingual-e5-small` option (config dimension change requires re-embed) |
| Windows: pgvector install | Docker image `pgvector/pgvector:pg16` |
| LiveKit browser permissions/TURN | Cloud has TURN; HTTPS/localhost for mic access |
| Tavus grounding mismatch | Optional; custom-LLM facade or hide |
| Sarvam model names/limits change | Env config; verify at build time |
| Hallucinated policy | Grounding validator + abstain + labelled sample KB |
| Fake-looking integrations | `/health/integrations` shows real status; UI shows "not configured" states |
| Scope creep | Phase gates; no LMS features |

## 20. Credentials I will need later (never in source)

`GROQ_API_KEY` or local Ollama; `LIVEKIT_URL/API_KEY/API_SECRET`; `SARVAM_API_KEY`; `TAVUS_API_KEY` + persona/replica IDs; n8n URL + shared HMAC secret; `DATABASE_URL`; `JWT_SECRET`. Provided via local `.env` only.

---
**Awaiting your approval** (and answers to §0) before Phase 1.
