# Harness integration plan (as executed)

This is the plan from the three briefs, in the order I executed it, with the **actual status** of every item. "Verified" means an automated test or the real-browser run exercised it. Where I could not verify something it says so.

## Phase 0: audit
Read the existing code before changing anything: orchestrator, RAG, ledger, escalation, agent console, LiveKit/Sarvam/n8n integrations, the DB schema and the frontend shell. Everything below **adds** to it; the working support flow (chat, ledger, RAG, escalation, calls) was not rewritten. Repository research: [repository-analysis.md](repository-analysis.md).

## Phase 1: Techsnap-inspired website (first, per the priority brief)
All pages use the DESIGN.md tokens, the shared nav/footer, loading/empty/error states, and are labelled as a demo.

| Page | Route | Real behaviour | Simulated / limited |
|---|---|---|---|
| Home | `/` | Live course list, links to every feature | |
| Courses + detail | `/courses`, `/courses/:code` | Search/filter, curriculum, enrolment, progress | Catalogue and the checkout payment are simulated |
| Lesson player | `/learn/:course/:lesson` | Server-authorised playback (HTTP 403 when access is not active), real `<video>` over HTTP range streaming, video state reporting | Every lesson plays the same generated sample clip |
| Career roadmaps | `/roadmaps` | Steps, linked courses, follow/unfollow | Sample roadmaps |
| Online compiler | `/compiler` | JavaScript runs in a Web Worker with a 3 s limit; infinite loops are stopped | **Only JavaScript.** Python/Java/C++ are disabled and say why |
| AI mock interview | `/mock-interview` | Type or dictate (Sarvam), model-scored feedback with a labelled keyword-rubric fallback, microphone check | Quality depends on the selected model (see STATUS) |
| Interview prep | `/interview-prep` | Question banks, mark-as-practised, jump to practice | Sample questions |
| Mock tests | `/mock-tests` | Autosave, countdown, submit, background grading with polling, reviewable result | Sample questions; countdown never auto-submits |
| Resume + ATS | `/resume` | Background-generated resume, ATS keyword/structure score | ATS is a deterministic checker, **not** a real employer ATS |
| Snappie AI | `/snappie` | Chat via the selected model, answer shows which model replied | |
| Events, Jobs | `/events`, `/jobs` | Filter, register/save/apply | Sample data; "Apply" sends nothing to anyone |
| Community | `/community` | Posts, replies, likes | Three sample posts are seeded and labelled |
| Login/Register, Dashboard | `/login`, `/dashboard` | Real auth; progress, attempts, model picker, monitoring consent | |

## Phase 2: floating ResolveIQ assistant
Bottom-right bubble on every site page: knows the current page, remembers the conversation (session), shows sources, has "It worked / Didn't work", a model selector with provider health, "Talk to a human" (reuses the existing escalation + callback flow) and the incident card (consent → investigate → approve → verified / escalated). Staff do not see it. **Verified** in a real browser.

## Phase 3: human agent dashboard
Existing queue/context/call/ticket screens were kept. Added: the **Incidents** page (production vs developer filter, evidence timeline, hypotheses with confidence labels, recovery attempts and their verification verdicts, browser screenshot, typed agent trace, tool audit) and an **incident card inside the escalation context** (so a human opening an escalated request sees what was detected, tried and verified). **Developer Mode** page for admins.

## Phase 4: backend integration
FastAPI + Pydantic + SQLAlchemy + Postgres/pgvector, one Alembic migration, no duplicate endpoints or tables. New routers: `/assistant`, `/platform`, `/telemetry`, `/incidents`, `/dev`.

## Phase 5: model router
Providers: `gemma-local` (Ollama), `groq`, `gemini-flash`, `gemini-pro`, `openrouter`, `custom`.
Health checks (30 s cache), latency/ok-rate stats, JSON-schema validation with one repair retry, disclosed fallback, keys never leave the backend (`/assistant/models` returns no secrets). Per-student preference. **Verified with unit tests** for Ollama failure, fallback rules, local-selection-never-leaves-the-machine and structured-output repair; **Gemini/OpenRouter/custom were not called** (no credentials). Cost is not measured. Fusion deferred (D24).

## Phase 6: RAG + agents
Eight roles, all typed Pydantic messages persisted per run:

| Agent | Responsibility | Uses a model? |
|---|---|---|
| Supervisor | State machine and decisions | No |
| Context | Assembles subject, student, page, recent evidence | No |
| Diagnostic | Deterministic checks → hypotheses with confidence; optional model hypotheses marked `unverified` | Optional, never decisive |
| Knowledge | Retrieves from the existing RAG; extractive answer with citations | No (extractive) |
| Browser | Playwright inspection of the page (consented, read-only) | No |
| Resolution | Plans allowlisted actions, executes via the tool registry | No |
| Verification | Re-reads real state; `verified / failed / inconclusive` | No |
| Escalation | Ticket + handover labelled VERIFIED / INFERRED / ASSUMED | No |

There are no placeholder agents: each one has code that runs in the end-to-end flow. The "memory" requirement (never repeat a failed step) is the existing ledger, plus the per-incident attempt list and max-2-failed-fixes rule.

## Phase 7: Browser Agent
Playwright + Edge. Consent, ownership, expiry, read-only token, allowlists, audit, masking, screenshot only with consent. **Verified** in the real-browser run: the agent opened the lesson page as the student, recorded the failed request, console errors and the denied-playback state, and took a screenshot. Stagehand, html2canvas and OpenReplay are **not** integrated (D20–D22).

## Phase 8: one end-to-end recovery
`backend/scripts/e2e_playback.py` drives a real Edge window against the running app:
1. Sign in as seeded student `TS-1001`; monitoring is **off** by default and the student turns it on.
2. Browse normally → **no incident** (negative control).
3. Open a lesson → the playback API **genuinely** returns 403 (payment succeeded, access never granted).
4. ResolveIQ nudges the student unprompted; one grouped incident exists.
5. Student chooses "check it and look at the page" → Browser Agent evidence + deterministic diagnosis (**confirmed**: access sync gap).
6. Student approves the re-sync → tool runs → independent verification (database state, playback authorisation, and a second browser look) → `verified_resolved`.
7. The video then plays (`currentTime` advances).
8. The script restores the seeded state afterwards.
The *unsuccessful* branch (payment pending → no recovery possible → escalation with full context) is covered by Developer Mode scenario `video_payment_pending`.

## Real-world detection + Developer Mode (third brief)
| Requirement | Status |
|---|---|
| Passive frontend monitoring: JS errors, unhandled rejections, console errors, failed/slow/timed-out API calls with trace ids, video state, submission state, job state, AI feature state, mic errors | Built; verified end to end for API/video/state; each rule covered by detector tests |
| Backend monitoring: 5xx and exceptions with trace id, DB connectivity, model health, background job state; OTel spans in an in-process ring buffer | Built; sweeper + checks verified; OTLP export and Sentry **not verified** (no endpoint/DSN) |
| State-based detection: stuck test submission, stuck resume job, access/payment mismatch, AI unresponsive, mock-interview mic loss | Built; Developer Mode scenarios verify each; "mock interview connection lost" is covered only as mic failure (there is no live interview connection in this build) |
| Evidence correlation → hypotheses (confirmed / probable / unverified) from deterministic checks only; transient vs persistent; user-specific vs service-wide | Built and tested |
| Authorised recovery with approval for sensitive actions, independent verification, human escalation | Built and tested |
| False-alert controls: thresholds, dedupe, grouping, session correlation, confidence, cooldown, closing transient incidents on success | Built and tested |
| Developer Mode separate from Production: separate `mode`, throw-away fixture users, "SIMULATED" labels, same core logic | Built and tested |
| Don't create artificial failures in Production Mode | Honoured: the only production failure used is the seeded data's real 403 |
| Don't hard-code diagnostic outcomes | Scenarios state *expected* results; the runner compares them to what the pipeline did, with a ground-truth check independent of the verifier |

## Metrics
Measured by Developer Mode (`/dev/evaluate`): detection recall, false alerts on normal activity, diagnosis accuracy, outcome accuracy, escalation accuracy, false-recovery rate, stage latency. **Not measured**: unsupported-answer rate of the chat (needs a labelled question set), browser-action success rate over many runs, model cost, resolution accuracy on real students. The scenario set is small and hand-written: the numbers describe this suite, not real-world performance.

## Deferred / not done
Multi-model fusion · Stagehand · OpenReplay · frontend Sentry · html2canvas · multi-language compiler · Tavus (replaced by Beyond Presence earlier) · cost tracking · vision input · a real-time "interview connection lost" signal.
