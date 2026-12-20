# ResolveIQ — simple user guide

Everything below runs on your own machine. **Real** means it talks to a real service and was exercised; **demo** means the content is invented for the prototype (the website is a Techsnap-*inspired* demo, not Techsnap's real catalogue).

## 1. Start it

| What | Command (PowerShell, from the repo root) | URL |
|---|---|---|
| Backend API | `backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --port 8000` | http://localhost:8000 (API docs at `/docs`, development only) |
| Website + assistant | `npm --prefix frontend run build` then `npm --prefix frontend run preview` | http://localhost:5173 |
| Local model (Gemma) | `ollama serve` (the default model is `gemma3:1b`) | http://localhost:11434 |

The backend does not auto-reload: restart it after code or `.env` changes. Keys live only in the git-ignored `.env` (copy `.env.example`).

## 2. Accounts

| Role | Where | Sign in with |
|---|---|---|
| Student (demo) | http://localhost:5173/login | `student1@demo.example.com` (paid, access never granted — good for the access scenario), `student2@demo.example.com` (payment pending). Password: `SEED_STUDENT_PASSWORD` in `.env` |
| Support agent | same login page → opens the Admin Panel (`/agent`) | `agent1@demo.example.com`, `agent2@…` · password `SEED_AGENT_PASSWORD` |
| Admin | same login page | `admin@demo.example.com` · password `SEED_AGENT_PASSWORD` (can also assign cases and run Developer Mode) |
| Anyone new | **Join free** on the site | any email + password (8+ characters) — a fresh, empty student |

Use **two browser profiles** (or a normal and a private window) to be a student and an agent at the same time: one browser profile holds one login.

## 3. Using the student side

* **Browse**: Courses, Roadmaps, Mock tests, Resume & ATS, Mock interview, Interview prep, Online compiler (JavaScript only), Events, Jobs, Community, Dashboard. Every page carries the *Demo prototype* banner. The first lesson of each course is a free preview; other lessons need enrolment (payment is simulated). **Every lesson plays the same sample clip** — the page says so.
* **Ask ResolveIQ**: the round button at the bottom right, or **Full support page** (`/student`). It knows which page you are on. Try:
  * a normal question — *"How do I reset my password?"* → answer with the help-article it came from;
  * a problem — *"My lesson video isn't playing"* → one step at a time; tell it *"I already tried that"* and it will never suggest that step again;
  * an app question on a lesson page — *"Why is every lesson showing the same demo video? Investigate the current lesson and tell me what is wrong."* → it checks the server and your player, separates what it **verified** from what your browser **reported**, and says plainly that source-code changes are for a developer;
  * *"I want to talk to a human"* → a human request is created with the whole conversation attached.
* **Model**: sliders icon in the assistant → choose Gemma (local, default), Groq, or others once their keys exist (shown as *Awaiting credentials* until then). Choosing Gemma never silently uses a cloud model.
* **Automatic problem detection** is **off** until you switch it on in *Dashboard → monitoring*. When on, ResolveIQ watches only technical state (page errors, failed requests, stuck video), never typed text or page content, and asks before changing anything.
* **Voice**: *Full support page → AI voice* (speak → speech-to-text → grounded answer → spoken reply; English, Hindi, Telugu). It is an AI, not a person. The **Show avatar (beta)** button was broken (audit defect D-01); a fix is implemented but NOT yet verified with a real avatar session. If it does not appear within about 20 seconds, the normal AI voice keeps working.

## 4. Getting a human, then a voice call

1. Student: ask for a human (button or sentence). The request appears in the Admin Panel.
2. Agent: sign in → set **Available** → **Accept request**. The case opens with the AI summary and the full conversation; the student sees *"<name> from support has joined"* in the **same** conversation and never has to repeat anything. The AI stops replying while a human is on the case.
3. Both sides can chat. For voice, the student presses **Request a voice call** (or the agent presses **Start voice call**); the other side accepts; both pills show **Connected** only after both browsers confirm the WebRTC link. Mute / End are on the pill. The agent can **Mark resolved** (a note is required).
4. Microphone permission is needed; browsers allow it only on `https://` or `http://localhost`. For a second laptop use the LAN HTTPS steps in `docs/WEBRTC_CALLS.md`.

## 5. Admin Panel / Developer Mode

`/agent` (agents and admins): queue, your open cases, AI summary, ticket tools, incidents. **Developer Mode** (admin only, `DEVELOPER_MODE=true`) runs 11 controlled, clearly labelled SIMULATED scenarios on `@dev-fixture.example.com` users — never on real students.

## 6. Real vs demo — at a glance

| Real (exercised) | Demo / simulated | Not configured / not working |
|---|---|---|
| FastAPI + Neon Postgres/pgvector, RAG with citations, failed-step memory, escalation + human handover, WebRTC signalling and audio between two browser windows on one machine with a fake microphone (no two-laptop test), LiveKit server API, Sarvam STT/TTS, Groq, Gemma/Ollama, consent-gated monitoring, incident approval and independent verification | Course/job/event catalogue, payments and enrolment, ATS score, Developer Mode data, the *same clip in every lesson*, knowledge-base articles (18 samples; policy numbers are invented) | Beyond Presence avatar (was broken; fix implemented, not yet verified with a real session), Gemini ×2 / OpenRouter / custom model (no keys), n8n and Slack (no instance), TURN relay, Sentry/OTel |

Full details, evidence and open defects: `docs/COMPLETE_END_TO_END_AUDIT.md`.
