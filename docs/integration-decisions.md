# Integration decisions

Each entry: the choice, what was rejected, and why. Decisions the **user** made are marked 👤; the rest are mine and can be reversed.

## Priorities and conflicts in the briefs

| # | Decision | Why |
|---|---|---|
| D1 | **Website first, then assistant, dashboard, integration, router, agents, browser, one recovery demo** (the Four-Hour Priority order), instead of the harness-first order in the first brief. | The later brief explicitly corrected the priority. Everything else needs a real product to observe. |
| D2 | **Default model stays Gemma via Ollama** (`DEFAULT_MODEL_ID=gemma-local`), not Gemini Flash. | 👤 Earlier instruction: "whole assistant should work Gemma via Ollama". The harness brief only *proposed* Gemini Flash as a default and also says never to silently replace an explicit selection. Setting `DEFAULT_MODEL_ID=gemini-flash` switches it. |
| D3 | **Gemma/Ollama is never removed**; it is always listed, selectable and shown in settings. | Hard requirement in the brief. |
| D4 | An **explicit local selection never falls back to a cloud model.** A *default* selection may fall back (`ALLOW_MODEL_FALLBACK`), and every fallback is disclosed in the answer (`fallback_from`). | Privacy: a student who chose "local" must not have their text sent to a third party without being told. |
| D5 | Gemini, OpenRouter and "custom endpoint" providers are implemented but **report `not_configured` ("awaiting credentials")** because no keys were supplied. | I must not fake integrations. They have not been called against the real services. |
| D6 | Vision input is **not** wired for any provider. `Provider.vision` is `false` for `gemma3:1b`. | Only offered when a model supports it. The Browser Agent returns structured DOM/state evidence instead of sending screenshots to a model. |

## Detection and privacy

| # | Decision | Why |
|---|---|---|
| D7 | **Monitoring is off by default and consent-gated** (`users.diagnostics_consent`, toggled by the student). The server drops events from non-consenting students (`reason: no_consent`). | The student's browser is reporting about them. Consent must be real, revocable and enforced server-side, not only in the UI. |
| D8 | **Fixed event vocabulary + per-kind field allowlist**; unknown fields dropped; emails, phones, tokens masked; URLs lose query/fragment; ids collapsed. Never: page content, form values, keystrokes, cookies, tokens. | Data minimisation. `sanitize.py` is unit-tested. |
| D9 | **Thresholds, not single events**: a playback `403` is deterministic and opens an incident immediately, but a single 5xx or a 4-second buffer does not. Repeated failures of the *same endpoint*, stalls beyond `DET_VIDEO_WAIT_S`, stuck jobs/attempts (state sweep). A later success closes transient incidents. | Reduces false alerts. All thresholds are in `.env`. |
| D10 | **De-duplication with a per-student advisory lock** and **related-kind merging** (a "paid but locked" state and a "denied playback" are one incident, not two). | The first real-browser run created three incidents for one cause; the race and the double report were found by that run and fixed. |
| D11 | Production detection uses **no manufactured failures.** The seeded student `TS-1001` really has a successful payment and un-granted access, so the lesson API *genuinely* answers 403. | The brief forbids artificial failures in Production Mode. |
| D12 | **Root cause comes only from deterministic checks.** An LLM may add hypotheses, but they are stored `unverified`, tagged `source="llm"`, and cannot choose or approve an action. | Prevents invented causes from driving recovery. |

## Recovery

| # | Decision | Why |
|---|---|---|
| D13 | Tools are an **allowlist with permission levels**: `read_only`, `low_risk` (own data, idempotent: `retry_resume_job`), `approval_required` (`sync_enrollment_access`, `requeue_grading`, `set_model_preference`), `forbidden` (`retry_payment`, `submit_assessment`, `modify_account_details`, `delete_file`, `run_shell`, `run_sql`). No shell or SQL access for any model. | Brief: "controlled resolution engine". Forbidden tools are refused even with approval and the refusal is audited. |
| D14 | **Verification never trusts the tool.** It re-reads the platform state; verdicts are `verified`, `failed`, `inconclusive`. Client-side problems (microphone, slow video, expired session) stay **`inconclusive` until the student's own browser reports success**. | A fix that "returned ok" is not a fix. Developer Mode counts tool claims the verifier rejected. |
| D15 | **Max 2 failed verified fixes per incident**, then escalate; the student can also decline or ask for a human at any step. | Per-incident counter (idea from Miguok/fable-harness). Prevents retry loops. |
| D16 | **Developer-Mode data cannot be acted on by production paths and vice-versa.** The tool executor checks `incident.mode` against the user's fixture domain (`@dev-fixture.example.com`). | Keeps the test facility from touching real students even if an id is passed by mistake. |

## Browser Agent

| # | Decision | Why |
|---|---|---|
| D17 | **Playwright (sync API) driving the installed Microsoft Edge** (`channel="msedge"`). `BROWSER_CHANNEL` can be changed or emptied to use Playwright's own Chromium. | No ~150 MB browser download needed; Edge is present on Windows. Verified working from the backend worker thread. |
| D18 | The Browser Agent opens the page with a **short-lived, read-only diagnostic session** (`scope=diag` refresh cookie injected by the backend process; the API rejects every non-GET with that token). The credential is never returned, logged or shown to a model. Consent is required (`student_response=browser`), the session row records owner and expiry, all actions go to `tool_audit`. | Brief: session ownership, consent, no credentials to an LLM, no auto-submit/payment/CAPTCHA bypass. |
| D19 | Navigation allowlist (same-origin paths) and click allowlist (`retry-playback` etc.). Anything containing *submit/upload/delete/pay/enroll/save-profile* is denied. | Approval-required and destructive actions are never performed by the browser. |
| D20 | **Stagehand not integrated.** | It adds an AI-driven action layer that would need a model + API budget and is exactly the "unrestricted control" the brief warns against. Deferred per the four-hour brief. |
| D21 | **html2canvas not integrated; screenshots are server-side Playwright captures, only with consent.** | A client-side DOM screenshot captures whatever is on the student's screen. A server capture of an allowlisted page, taken only after consent, is easier to bound. |
| D22 | **OpenReplay not integrated** (session replay); **Sentry** backend init exists and is inert without `SENTRY_DSN`; no frontend Sentry. | Session replay is the highest-privacy-risk item and needs a project key. Sentry code path is untested against a real DSN. |
| D23 | **OpenTelemetry**: FastAPI instrumentation + an in-process ring-buffer exporter keyed by trace id; the frontend sends W3C `traceparent` so a failed request can be tied to backend spans. OTLP export only if `OTEL_EXPORTER_OTLP_ENDPOINT` is set. | Gives the Diagnostic agent real backend evidence without running a collector. OTLP path is not verified. |

## Scope

| # | Decision | Why |
|---|---|---|
| D24 | **Multi-model fusion deferred** (design in [repository-analysis.md](repository-analysis.md)). | The four-hour brief said defer it; the safety property it would add (models never decide alone) is already enforced by D12. |
| D25 | **Online compiler runs JavaScript only**, in a Web Worker with a 3 s limit. Python/Java/C++ are listed but disabled with an honest reason. | A real multi-language runner needs a server-side sandbox, which I did not build and will not fake. |
| D26 | **Website content is demo data and says so** (banner, footer, per-page notes). Payments, jobs, events, certificates, ATS are simulated; the ATS checker states it is not a real employer ATS. | Brief: do not claim real Techsnap systems. |
| D27 | **No new infrastructure** (no Redis/Celery/Kafka): in-process worker threads, DB-backed state, a sweeper loop. | One-person hackathon scope. Consequence: a backend restart can strand a background job, which the sweeper then detects as a real "job stuck" incident. |
| D28 | Developer Mode is **admin-only and off unless `DEVELOPER_MODE=true`**. `.env.example` ships `false`; the local `.env` has it `true` so you can use it. | It creates test rows. A production deployment must not expose it by accident. |
| D29 | No repository code copied; ideas only. | See [repository-analysis.md](repository-analysis.md): two repos have no visible licence. |
