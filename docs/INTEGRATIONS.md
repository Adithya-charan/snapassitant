# Integrations — setup and honest test status

Check live status any time: `GET /api/v1/health/integrations` → `not_configured` | `configured_untested`
(that endpoint only checks that credentials exist; it does not call the vendor — real checks are the tests below).

| Integration | Used for | Env vars | Verified how | Not verified |
|---|---|---|---|---|
| **Neon PostgreSQL + pgvector** | all data, vector + full-text search | `DATABASE_URL` | Migrations applied; every API test runs against it | — |
| **Ollama (Gemma, embeddinggemma)** | main assistant, embeddings | `LLM_PROVIDER=ollama`, `LLM_MODEL`, `OLLAMA_BASE_URL`, `EMBEDDING_*` | Real calls in `tests/test_flow.py` and the RAG eval | Quality of Hindi/Telugu *answers* from `gemma3:1b` (routing/templates are tested, free-text generation is weak) |
| **Groq `openai/gpt-oss-120b`** | AI-voice turns only | `GROQ_API_KEY`, `REALTIME_LLM_*` | Live call; voice-turn test asserts the answer is grounded with sources | Behaviour under Groq rate limits |
| **LiveKit Cloud** | human student↔agent calls | `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | Rooms created/deleted; scoped 10-min tokens; two participants join and exchange data (`tests/test_livekit.py`); two real browser sessions connected and ended a call through the UI | **Audio/video media**: the browser pane here blocks the microphone, so mic capture and audible playback were not exercised. The webhook endpoint (`/webhooks/livekit`) is signature-checked in code but no event from LiveKit was received (needs a public URL) |
| **Sarvam AI** | STT + TTS, EN/HI/TE | `SARVAM_API_KEY`, `SARVAM_STT_MODEL=saaras:v3`, `SARVAM_TTS_MODEL=bulbul:v3`, `SARVAM_TTS_SPEAKER` | TTS → STT round trip in all three languages through our API (`tests/test_voice.py`) | Real human microphone audio / accents / background noise; browser recording path (WAV encoder) was typechecked but not exercised with a mic |
| **Beyond Presence** | optional avatar | `BEY_API_KEY`, `BEY_AVATAR_ID` | Session created via API and the avatar worker joined a LiveKit room; session ended (`tests/test_voice.py`) | **Lip-sync of AI replies** (Beyond Presence expects the agent's audio over a LiveKit data stream — not implemented). UI labels it "avatar preview" |
| **n8n** | notifications + reports | `N8N_WEBHOOK_BASE`, `N8N_HMAC_SECRET` | Our delivery (path, JSON, HMAC) against a mock server; failure never blocks support; the workflows' signature-check code runs correctly in Node against our signatures | **The six importable workflows have never run inside a real n8n.** Delivery rows show `skipped_not_configured` until a URL is set |

## Added in the multi-agent upgrade

| Integration | Used for | Env vars | Verified how | Not verified |
|---|---|---|---|---|
| **Model router** (`app/llm/router.py`) | one entry point for every LLM call; health, latency, fallback, JSON-schema validation | `DEFAULT_MODEL_ID`, `ALLOW_MODEL_FALLBACK`, `OLLAMA_MODEL`, `GROQ_MODEL` | `tests/test_router.py` (17, no network: fallback rules, local selection never reaches a cloud model, structured-output repair, health states, no keys in status output); live Gemma + Groq calls in the flow tests | Cost tracking (not built); vision input (not wired for any provider) |
| **Gemma via Ollama** | default model, always selectable | `OLLAMA_*` | live | `gemma3:1b` is text-only and small: diagnosis never depends on it |
| **Gemini Flash / Pro** | selectable cloud models | `GEMINI_API_KEY`, `GEMINI_FLASH_MODEL`, `GEMINI_PRO_MODEL` | **Not tested: awaiting credentials.** UI shows "Awaiting credentials"; selecting is refused with HTTP 409 | Everything beyond the routing logic |
| **OpenRouter / custom OpenAI-compatible endpoint** | selectable cloud models | `OPENROUTER_*`, `CUSTOM_LLM_*` | **Not tested: awaiting credentials** | Everything beyond the routing logic |
| **Playwright + Microsoft Edge** | Browser Agent | `BROWSER_CHANNEL` (`msedge`), `BROWSER_HEADLESS`, `BROWSER_SESSION_MINUTES` | Real run: `scripts/e2e_playback.py` (opens the lesson as the student, records failed requests / console / video state, screenshot with consent) | Other browsers/OSes; behaviour on pages other than the lesson player |
| **OpenTelemetry** | trace ids from the browser to backend spans | `OTEL_EXPORTER_OTLP_ENDPOINT` (optional) | In-process ring-buffer exporter used by the Diagnostic agent; browser `traceparent` header tested | **OTLP export to a real collector** |
| **Sentry** (backend) | error reporting | `SENTRY_DSN` | Code path only | **Not tested: awaiting a DSN**; inert when unset |
| **Stagehand, OpenReplay, html2canvas** | — | — | **Not built** (see `docs/integration-decisions.md` D20–D22) | — |

## Beyond Presence: avatar id vs agent id
`BEY_AVATAR_ID` must be an **avatar** id (`GET https://api.bey.dev/v1/avatars`). The value first supplied was a Beyond Presence
*agent* id ("SnapAssist AI"); the app now uses that agent's avatar id (`694c83e2-…`). Rotate keys after the hackathon.

## n8n setup
1. Import `n8n/workflows/*.json` (Workflows → Import from file).
2. n8n environment: `RESOLVEIQ_HMAC_SECRET` (= `N8N_HMAC_SECRET`), `SLACK_WEBHOOK_URL`, `RESOLVEIQ_API_BASE` (e.g. `https://api.example.com`), `NODE_FUNCTION_ALLOW_BUILTIN=crypto`.
3. For the two scheduled workflows, create an *HTTP Header Auth* credential `Authorization: Bearer <staff access token>` and select it on the HTTP nodes.
4. Activate the workflows. Backend `.env`: `N8N_WEBHOOK_BASE=https://<your-n8n>/webhook` and the same HMAC secret.
Events sent: `escalation.created`, `escalation.accepted`, `callback.requested`, `ticket.updated` → paths `/webhook/<event-with-dashes>`.
The callback event deliberately omits the phone number; agents read it in the ticket.

## Privacy notes
- Secrets live only in `.env` (git-ignored). Nothing secret is sent to the browser; LiveKit tokens are per-participant, 10 minutes, room-scoped.
- `escalation.created` carries the AI summary (the student's problem description) to n8n. Point it only at an n8n you control.
- Sample knowledge-base content and the simulated platform (payments, access) are clearly labelled in the UI and in agent summaries.
