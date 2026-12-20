# Setup (Windows, PowerShell)

Prerequisites: Python 3.11 + [uv](https://docs.astral.sh/uv/), Node 20+, [Ollama](https://ollama.com), a Neon (or any PostgreSQL 15+ with pgvector) database.

## 1. Environment
```powershell
copy .env.example .env
```
Edit `.env` — never commit it (it is git-ignored). Required to run: `DATABASE_URL`, `JWT_SECRET`, seed passwords, `LLM_MODEL`.
Everything else is optional; features whose keys are missing report "not configured" at `GET /api/v1/health/integrations`
and their buttons degrade gracefully.

- **Neon:** use the *direct* connection string (remove `-pooler` from the host). The app also converts `postgresql://` → `postgresql+psycopg://`.
- Generate secrets: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

## 2. Models (Ollama)
```powershell
ollama pull embeddinggemma
ollama pull gemma3:1b        # or any larger Gemma that fits your RAM; set LLM_MODEL accordingly
ollama serve                 # skip if Ollama already runs as a service
```
`gemma3:1b` is small: answers are weak but every answer is grounding-checked and falls back to quoting the help article.

## 3. Backend
```powershell
cd backend
uv venv .venv --python 3.11
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
.venv\Scripts\alembic upgrade head
$env:PYTHONUTF8 = "1"
.venv\Scripts\python scripts\seed.py                 # demo users + simulated platform students
.venv\Scripts\python -m app.rag.ingest               # embeds knowledge_base/*.md (sample content)
.venv\Scripts\uvicorn app.main:app --port 8000
```
Demo logins (passwords are the `SEED_*` values in `.env`): `student1@demo.example.com`, `student2@demo.example.com`,
`agent1@demo.example.com`, `agent2@demo.example.com`, `admin@demo.example.com`.
`student1` is linked to simulated platform record TS-1001 (paid, access *not granted*), `student2` to TS-1002 (payment pending).

## 4. Frontend
```powershell
cd frontend
npm install
npm run dev        # http://localhost:5173 (proxies /api to :8000)
```

## 4b. Browser Agent, model router and Developer Mode (new)
```powershell
cd backend
.venv\Scripts\python -m playwright --version      # Playwright is installed with the backend; it drives the Edge you already have (BROWSER_CHANNEL=msedge)
alembic upgrade head                                  # adds the platform / monitoring tables (revision face146a17a0)
.venv\Scripts\python scripts\seed.py                # also seeds the sample community posts
```
- Defaults are in `.env.example`: `DEFAULT_MODEL_ID=gemma-local`, `ALLOW_MODEL_FALLBACK=true`, `BROWSER_*`, `DET_*` thresholds, `DEVELOPER_MODE=false`.
- Gemini / OpenRouter / custom endpoints need keys; without them the model picker shows **"Awaiting credentials"**.
- **Developer Mode** is off unless `DEVELOPER_MODE=true`; then sign in as `admin@demo.example.com` → *Developer Mode*. It creates only throw-away `@dev-fixture.example.com` users and removes them.
- Restart the backend after changing code or `.env` (it does not auto-reload).
- For long browser test runs prefer the production build over the dev server: `cd frontend; npm run build; npm run preview` (same port and API proxy).

## 5. Try the main story
1. Sign in as `student1`, ask: *"I purchased a course, but I cannot access it."* → the assistant checks the (simulated) account, then suggests step 1.
2. Press **Didn't work** → a different step is suggested; the side panel lists what was tried.
3. In a second browser profile sign in as `agent1`, set **Available**.
4. Student: **Talk to a human** → agent sees the card with summary → **Accept call** → student **Join call**.
   (Use two *different browser profiles*: sessions share a refresh cookie per browser.)

## 6. Try the automatic-detection story (real, not simulated)
1. Sign in as `student1` (paid, access never granted) on the website → **Profile → "Let ResolveIQ watch for problems"** → on.
2. Browse normally: nothing happens (that is a test of its own).
3. Open **Courses → Full-Stack → a lesson**: the player honestly shows "your access isn't active", and ResolveIQ offers help unprompted.
4. Choose *check it and look at the page* → the Browser Agent opens the page as you (read-only), finds the cause, asks permission to re-sync access → approve → it re-checks independently → the video plays.
   Reset for another run: `backend\scripts\e2e_playback.py` restores the seeded state when it finishes (or set the enrollment back to `not_granted`).
5. `student2` (payment still pending) shows the **escalation** branch: no fix is attempted, a human gets the full context.

## Quality gates
`npm run build`, `npm test`, `python -m pytest tests/test_unit.py tests/test_router.py`, the real-browser scripts in the README, and for the RAG threshold `python tests/eval/run_eval.py`.
