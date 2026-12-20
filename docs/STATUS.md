# Status — what is real, what is simulated, what is untested

Last full verification: 2026-12-20 (multi-agent upgrade on top of the original Phases 1–8).
**Backend 134 tests passing, frontend 19 tests passing, `tsc` clean, production build OK, three real-browser scripts passing (20/20, 12/12, 54 page visits clean).**
Tests that need a credential skip (never fake) when it is absent.
The first full backend run had 3 failures that were Neon connection drops (timeouts / "connection reset" in the log); the module was re-run and all 6 passed. Re-run the suite if your network is flaky.

## Verified in the multi-agent upgrade
| Area | Evidence |
|---|---|
| **Model router**: Gemma/Ollama always listed and selectable; explicit local selection never reaches a cloud model; fallback is disclosed; structured-output repair; health states (down / model not pulled / awaiting credentials); no key ever in `/assistant/models` | `tests/test_router.py` (17, no network) + `tests/test_api_platform.py` |
| **Consent + data minimisation**: nothing stored without consent; unknown fields, cookies, tokens, query strings, emails, phones dropped or masked; 50-event batch cap | `tests/test_monitoring_agents.py`, `tests/test_api_platform.py`, `frontend/src/test/monitor.test.ts` |
| **Detection and false-alert control**: a single 5xx or a 4 s buffer is ignored; 3 failures of one endpoint, a 20 s stall, a denied playback, stuck jobs/submissions are flagged; a success between failures resets the count; repeats are one grouped incident; transient stalls dismiss themselves; production and developer incidents never mix | `tests/test_monitoring_agents.py` (real Neon, throw-away fixture users) |
| **Tool safety**: forbidden tools refused even with approval and audited; unknown tools refused; approval-required tools do nothing without approval; a pending payment blocks the access re-sync; a production incident cannot act on a developer fixture | `tests/test_monitoring_agents.py` |
| **Verification is independent**: a tool that claims success but changed nothing is marked `failed`; state really changed → `verified`; action never ran → `failed` | `tests/test_monitoring_agents.py` |
| **Developer Mode** (11 controlled scenarios incl. a negative control, ground-truth checks) | `tests/test_devmode.py` (11 pass); also driven through the UI by `scripts/e2e_console.py` |
| **Real-world path, real browser** (Edge via Playwright, no simulated events): login → monitoring off by default → consent → normal browsing raises **0** incidents → lesson API genuinely answers 403 → ResolveIQ nudges unprompted → exactly **one** grouped incident → Browser Agent evidence + screenshot → **confirmed** diagnosis from deterministic checks → approval → fix applied → independent verification → the blocked lesson re-checks itself → video really plays (`currentTime` advances) → every step in the audit log → no JS errors; seeded state restored afterwards | `scripts/e2e_playback.py` → `docs/screenshots/e2e-output.txt` (20/20), screenshots `01…07-*.png` |
| **Human console**: admin sees Developer Mode, runs scenarios, opens the incident with hypotheses/evidence/audit; ordinary agent cannot run scenarios but can read incidents | `scripts/e2e_console.py` → `docs/screenshots/e2e-console-output.txt` (12/12), screenshots `08`, `09` |
| **Website**: 16 public routes + 11 signed-in routes at desktop and phone widths: no JS errors, no horizontal overflow, no empty pages, no `undefined`/`NaN` leaks, no unnamed buttons, no dead `#` links | `scripts/smoke_site.py` (54 visits; it found and I fixed two phone-width overflows). JavaScript compiler also run by hand, including the infinite-loop stop |
| **Read-only Browser Agent session**: a diagnostic token can read but every write (settings, telemetry) is refused | `tests/test_api_platform.py` |

## Verified (automated)
| Area | Evidence |
|---|---|
| Auth, RBAC, rate limits | `tests/test_auth.py`; students get 404 on others' conversations/escalations/calls and 403 on agent/analytics endpoints (`test_flow.py::test_isolation_between_students`) |
| Deterministic safety logic (failure/success/human/sensitive phrasing in EN/HI/TE + romanised, step mapping, grounding checks, chunker, password-check resilience) | `tests/test_unit.py` (49) |
| RAG quality | `tests/eval/run_eval.py`, 48 questions (40 in-KB, 8 off-topic): recall@5 **0.97**, MRR **0.91**; similarity threshold 0.45 keeps 100% of in-KB and abstains on 8/8 off-topic. *Small eval set; off-topic questions are obviously unrelated — treat as indicative.* |
| Context memory & "never repeat a failed step" | `test_flow.py::test_full_student_journey` (account check → step 1 → "already tried" → different step → button path → human) using real Neon, embeddings and Gemma |
| Escalation, summaries, atomic agent accept | `test_flow.py`: two agents race for one request → exactly one wins (200/409); summary lists failed steps |
| Real LiveKit | `test_livekit.py` + `test_flow.py`: room created, role-scoped 10-minute tokens, only participants get tokens, two clients join and exchange data, call end revokes tokens |
| Ticket rules | resolve/close refused without a resolution note; students cannot edit tickets |
| No-agent path | callback requires a valid phone; creates ticket; n8n delivery recorded as `skipped_not_configured` (not faked) |
| Voice | `test_voice.py`: Sarvam TTS→STT round trip in en/hi/te through the API; validation/auth; AI-voice turn through Groq returns a grounded, sourced answer and is stored as `modality=voice`; Beyond Presence session created, avatar joined room, session ended |
| n8n delivery | `test_n8n.py` (mock server: path, payload, HMAC, failures never raise) + workflow JSON sanity; signature-check code executed in Node |
| UI (manual, real backend, in the browser pane) | Student chat with sources and step buttons; failed step skipped and ledger panel updated; history reload; "Talk to a human" → agent queue card with summary → accept → student "Join call" → both connected to LiveKit → call ended from student side → agent view updated; ticket resolve blocked without note, note added, resolved; analytics from real data; responsive layout (sidebar ≥1000px, bottom nav on mobile) |

## Simulated / sample (labelled in the UI)
- **The whole student website** (catalogue, jobs, events, community seed posts, mock-test questions, every lesson plays the same generated clip, payment at enrolment). Banner on every page: *Demo prototype inspired by Techsnap*.
- **ATS checker and resume text**: deterministic rules (keyword/structure), not a real employer ATS. Mock-interview scoring says whether it came from the model or the keyword rubric.
- **Developer Mode data**: labelled SIMULATED, on `@dev-fixture.example.com` users that are deleted afterwards.
- **Techsnap platform data** (payments, access status): `SimulatedPlatform` with two fixture students. Swap `app/platform/adapter.py` for the real API.
- **Knowledge base**: 18 *sample* articles written for the demo. `support-policies.md` contains **invented** policy numbers — replace with real policy.
- Agents/students seeded by `scripts/seed.py`.

## Not built (deliberate, see `docs/integration-decisions.md`)
Multi-model fusion · Stagehand · OpenReplay · html2canvas · frontend Sentry · Python/Java/C++ in the compiler · cost tracking · image (vision) input · the "AI vs without-harness" comparison. The model-router and verification design leave room for the first two.

## Awaiting credentials / never exercised
- **Gemini Flash/Pro, OpenRouter, custom endpoint**: routing logic is tested; the providers themselves were never called. The UI shows "Awaiting credentials" and refuses to select them.
- **Sentry DSN, OTLP collector**: code paths exist and are inert without configuration; not run against real services.

## Not verified — please test before relying on it
0. **Browser Agent beyond the lesson player**: only the lesson page was inspected end to end. Other pages are allowed by the allowlist but untested. Microphone failures are detected from browser errors, but a real denied/working microphone was not exercised (the pane blocks it).
1. **Microphone capture and audible call/voice audio.** The browser pane blocks the mic, so the WAV recorder, call audio/video tracks and TTS playback were typechecked but not exercised with real devices. Do a two-person call test on two machines.
2. **Real n8n.** Workflows are exports that have never run in n8n. Backend delivery, signing and the verification snippet are tested; node wiring inside n8n is not.
3. **LiveKit webhooks** (`/webhooks/livekit`): signature check is in code; no event received (needs a public URL).
4. **Avatar lip-sync.** Beyond Presence expects the agent's audio over a LiveKit data stream; not implemented. UI says "avatar preview".
5. **Hindi/Telugu answer quality** from `gemma3:1b`. Language detection, templates, STT/TTS are tested; free-form generated answers in those languages from a 1B model are likely poor. Use a larger Gemma (`LLM_MODEL`) for demos.
6. **Load / concurrency.** One-person tests only. Latency per chat turn is 5–15 s (Neon round-trips ≈1.5 s each, embeddings ≈2 s, small local model).
7. Accessibility beyond semantics (labels, roles, focus, contrast tokens): no automated audit (axe) was run.

## Known limitations / deliberate choices
- Polling instead of WebSockets for queue/escalation status (atomic SQL accept prevents double assignment).
- Escalation summaries are rule-built (no LLM) so they cannot invent facts.
- Sessions: access token in memory + httpOnly refresh cookie. **One browser profile = one login**; use two profiles to test student + agent.
- **Developer Mode is on in this machine's `.env`** (`DEVELOPER_MODE=true`, added for testing); `.env.example` ships `false`.
- Backend does not auto-reload: restart it after code or `.env` changes. For long browser runs use `npm run build && npm run preview` — the Vite dev server crashed once under a long Playwright run.
- The Browser Agent writes screenshots to `backend/storage/diag/` (consented only). Test runs left none behind; remove old ones if you test more.
- The machine this was built on is memory-starved (≈1 GB free of 16 GB with Ollama loaded). Argon2 login can fail with "memory allocation"; the API now retries and answers 503 "busy" instead of "wrong password".
- Free-tier quotas (Neon, Groq, Sarvam, Beyond Presence concurrency, LiveKit) apply; limits return friendly errors.

## Hygiene
- Rotate every key that was pasted into chat after the hackathon.
- Dev database was cleaned of test users/conversations/tickets after verification; seed data and sample KB remain.
- `ollama serve` was started in the background for this work; stop it if you don't need it.
