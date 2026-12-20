# ResolveIQ — Techsnap context-aware AI support (Challenge 08)

An AI support assistant that remembers what a student already tried, never repeats a failed step, answers only from
Techsnap's knowledge base (with sources), and hands over to a human with the whole story when it can't help.
It also **notices problems on its own** (with the student's consent), investigates them with a small team of agents, fixes
only what it is authorised to fix, **independently verifies** the fix, and otherwise escalates with the evidence attached.

> The student-facing site is a **Techsnap-inspired demo** with sample data. It is not Techsnap's real platform.

| Doc | What it is |
|---|---|
| [docs/STATUS.md](docs/STATUS.md) | **Read first.** What is verified, what is simulated, what is untested. |
| [docs/SETUP.md](docs/SETUP.md) | Run it locally (Windows). |
| [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) | LiveKit, Sarvam, Groq/Ollama, Beyond Presence, n8n — setup and test status. |
| [docs/design.md](docs/design.md) | Original architecture and decisions (with an "As built" table of deviations). |
| [docs/architecture-before-after.md](docs/architecture-before-after.md) | What the multi-agent upgrade changed, with diagram, new tables, file map. |
| [docs/harness-integration-plan.md](docs/harness-integration-plan.md) | The plan by phase, with the real status of every item. |
| [docs/integration-decisions.md](docs/integration-decisions.md) | Every decision and what was rejected (Gemma/Ollama kept, Stagehand/fusion deferred, …). |
| [docs/repository-analysis.md](docs/repository-analysis.md) | The five harness repositories: licences, ideas taken, ideas left. No code was copied. |
| [DESIGN.md](DESIGN.md) | Techsnap visual tokens the UI follows. |

## What it does
- **Student chat** — grounded answers with sources, structured memory of tried/failed/skipped steps, "It worked / Didn't work" buttons, EN/HI/TE.
- **Escalation** — "Talk to a human" or automatic (repeated failures, sensitive topics, no KB answer). Creates a ticket + AI summary; a free agent accepts atomically; a real LiveKit call opens. No agent online → callback request, student can keep chatting.
- **Agent dashboard** — live queue, full context (summary, tried steps, platform data, transcript), call controls, tickets with required resolution notes, call history, knowledge-base search/upload, analytics.
- **Voice** — dictation and AI-voice replies through Sarvam; separate from the human call. Optional Beyond Presence avatar preview.
- **Automation** — n8n workflows for notifications and reports (never owns AI or state).
- **Techsnap-inspired demo site** — courses with a real video player, roadmaps, JavaScript compiler, AI mock interview, interview prep, mock tests, resume builder + ATS checker, Snappie AI, events, jobs, community, profile. Simulated parts are labelled.
- **Floating ResolveIQ assistant** — on every page; knows which page the student is on; model picker (Gemma via Ollama is always available; cloud models show "awaiting credentials" until a key is set).
- **Automatic issue detection (opt-in)** — passive, consent-gated monitoring → incident → Context / Diagnostic / Knowledge / Browser / Resolution / Verification / Escalation agents. Root causes come from deterministic checks, never from a model's guess. Fixes use an allowlist of typed tools; payments and assessments are never touched.
- **Browser Agent** — Playwright drives a read-only, consented, time-limited session to see what the student sees (console, failed requests, video state, screenshot).
- **Developer Mode** (admin, `DEVELOPER_MODE=true`) — controlled, labelled-SIMULATED scenarios on throw-away users; measures detection, false alerts and diagnosis accuracy against ground truth.

## Quick start
See [docs/SETUP.md](docs/SETUP.md). In short: fill `.env` (from `.env.example`), `ollama serve`, then
backend `uvicorn app.main:app` and frontend `npm run dev` → http://localhost:5173.

## Tests
```powershell
cd backend
.venv\Scripts\python -m pytest tests/test_unit.py tests/test_router.py     # fast, no network
.venv\Scripts\python -m pytest tests                                         # full: needs Neon, Ollama and the other keys; slow (~15 min)
cd ..\frontend; npm test; npm run build
```
Real-browser end-to-end runs (start backend on :8000 and the frontend on :5173 first; credentials are read from `.env`, nothing is printed):
```powershell
backend\.venv\Scripts\python backend\scripts\e2e_playback.py   # student → lesson 403 → consent → investigate → approve → verified → video plays
backend\.venv\Scripts\python backend\scripts\e2e_console.py    # admin/agent console + Developer Mode scenarios
```
Tests that need a credential are **skipped, never faked**, when it is missing. Exact results and what is still unverified: [docs/STATUS.md](docs/STATUS.md).
