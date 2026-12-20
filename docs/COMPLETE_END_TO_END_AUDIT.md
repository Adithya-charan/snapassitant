# ResolveIQ – Complete End-to-End Audit

Status labels: **WORKING** (exercised and independently verified) · **PARTIALLY WORKING** · **FAILING** · **BLOCKED** · **NOT CONFIGURED** · **NOT IMPLEMENTED** · **SIMULATED**.
No key, password or token appears in this report. Raw evidence is in `docs/audit/evidence/`.

> **This audit is NOT complete.** Not run or not finished: the performance probe, the RAG eval, two of the three backend test partitions, and the real-session test of the avatar fix. Section 16 lists exactly what is and is not proven.

## 1. Executive summary
- Core student journey, grounded answers with citations, the "never repeat a failed step" ledger, deterministic escalation, human takeover, WebRTC human calls (single machine) and the lesson-video fix are **verified working**.
- The Beyond Presence avatar was **FAILING** (root cause found with real sessions). A fix is implemented and passes offline tests, TypeScript, unit tests and build, but has **not yet been verified against a real avatar session**.
- Real defects found: duplicate escalations under simultaneous clicks, admin cannot reassign a case, a false "sandbox" claim in the online compiler that lets pasted code steal the session, weak Hindi / romanised-Hindi handling, missing security headers.
- Not configured (so untested): Gemini, OpenRouter, custom model, n8n/Slack, Sentry/OTel, TURN.

## 2. Feature test matrix
| Feature | Status | Evidence |
|---|---|---|
| Student sign-in, courses, lesson player | WORKING | smoke/e2e runs earlier; `e2e_lesson.py` 19/19 |
| Lesson video troubleshooting (page-aware diagnosis) | WORKING | `lesson-before-fix.txt`, `lesson-replies.md`, 7 backend + vitest tests |
| Grounded Q&A with citations | WORKING | `assistant-probe.txt` (in-scope answer cited) |
| Abstention on off-topic / injection / other-student data | WORKING | probe: 3 off-topic abstain, injection, other-student all PASS |
| Troubleshooting ledger, no repeated step, escalate on repeats | WORKING | probe section A, all PASS |
| Sensitive / "human please" escalation | WORKING | probe: `sensitive`, `user_request` |
| Hindi (Devanagari) answers in Hindi | FAILING | replied with the English article text |
| Romanised Hindi | FAILING | no article found, English abstention |
| Telugu | PARTIALLY WORKING | only the localized "I don't know" template was exercised |
| Model selection (Gemma, Groq honoured; unconfigured → 409; no silent fallback) | WORKING | probe section E |
| Human handoff: agent sees context, one winner on accept, ownership, takeover, resolve, reject, cancel | WORKING | `handoff-probe.txt` 23/26 |
| Duplicate "talk to a human" requests create one case | FAILING | D-03 |
| Admin reassigns a case | FAILING | D-04 |
| WebRTC human voice call | PARTIALLY WORKING | 25/25 on one machine with a fake mic; no two-laptop, real-voice, NAT or TURN test |
| AI voice (Sarvam STT→LLM→TTS, en/hi/te) | WORKING | `providers.txt` round-trip 100 % word overlap |
| Beyond Presence avatar | FAILING → fix UNVERIFIED | D-01 |
| Online compiler | PARTIALLY WORKING | runs code; sandbox claim false (D-02) |
| Security (auth, roles, injection, CORS, rate limit) | PARTIALLY WORKING | 22 pass / 2 flagged |
| n8n workflows → Slack | NOT CONFIGURED / SIMULATED | delivery tested only against a mock |
| Sentry / OpenTelemetry | NOT CONFIGURED | |
| Gemini Flash/Pro, OpenRouter, custom model | NOT CONFIGURED | return 409 on selection |

## 3. Student journey results
Login → ask → cited answer → "already tried that" → next, different step → repeated failures → escalation: all PASS (`assistant-probe.txt` A). Lesson-page journey: real Edge, 19/19. Weak spots: Hindi/romanised Hindi (D-05), slow answers (D-12).

## 4. AI / RAG evaluation
20/22 checks pass on a clean run (`assistant-probe.txt`); the 2 failures are the Hindi cases. A first run under heavy concurrent load produced false failures from an over-strict check (fixed) and one `system_error` escalation (fail-safe behaviour). The retrieval eval (`tests/eval/run_eval.py`; earlier STATUS figures: recall@5 0.97, MRR 0.91, 8/8 abstained) was **not re-run**. The knowledge base is 18 **sample** articles; `support-policies.md` contains invented policy numbers (the UI labels sources "(sample content)"). Observation: a card number typed by a student is stored unmasked in the conversation and visible to agents (D-10).

## 5. Provider status matrix (`providers.txt`)
Neon (pgvector) WORKING · Ollama + gemma3:1b WORKING (2.5 s) · Groq gpt-oss-120b WORKING (365 ms) · Sarvam STT/TTS WORKING · LiveKit server API WORKING · Beyond Presence key and avatar id valid, plan 1500 s (12 s used before this fix's tests) · Gemini/OpenRouter/custom, n8n, Sentry/OTel, TURN NOT CONFIGURED.

## 6. Monitoring / recovery results
DB engine uses pre-ping, recycling and keepalives; embedding failure escalates as `system_error`; model router has health cache and fallback order. No generic retry library. Fault-injection (killing providers) was **not** exercised in this audit.

## 7. Admin handoff results (`handoff-probe.txt`)
23/26. PASS: auth checks, full context for the agent, exactly one of two simultaneous accepts wins (200/409), other agents blocked from read/message/resolve/reassign, same conversation continues, AI silent while human owns, resolve needs a note, reject and cancel. FAIL: D-03, D-04.

## 8. Voice / avatar results
Voice: see matrix. Avatar, real sessions before the fix: the product's token shape produced a room where the avatar joined but published **0 tracks** (9 provider sessions stuck `to_start`), while the UI said "connected". With the documented shape (agent-kind participant, `lk.publish_on_behalf`) the avatar published video (469 frames/20 s) and audio. Also found: AI speech was played locally and never sent to the avatar, so lip-sync was impossible; the room limit of 2 blocks the extra agent participant. Fix (D-01) implemented; **not verified with a real session**.

## 9. n8n / Slack results
Six workflow files exist; HMAC check present in 4; no literal Slack URLs. No n8n instance configured → nothing executed live. **SIMULATED/untested.**

## 10. Security findings
Pass: anonymous routes, no 5xx, student token refused on 21 staff routes, tampered/expired/alg=none tokens 401, cross-student 404, bad input 422, stored XSS inert, CORS blocked, brute-force 429, no secret outside `.env` (263 files scanned). Flags: D-02 (Medium), D-06, D-07, D-08. Rotate all keys after the hackathon.

## 11. Measured performance
The dedicated probe (`audit_perf.py`) was **not run**. Partial numbers from the AI probe on this memory-starved machine: model-answered replies p50 ≈ 10 s, max ≈ 68 s; deterministic replies p50 ≈ 6 s; Neon ≈ 1.5 s/query. Treat as indicative only.

## 12. Defects
| ID | Sev | Defect | Repro → expected / actual | Root cause | Correction |
|---|---|---|---|---|---|
| D-01 | High | Avatar never appears / never lip-syncs | Click "Show avatar" → video + spoken replies / "connected" with no video, voice played locally | Avatar token was a plain participant, no agent participant, no audio sent to provider, room cap 2 | **Implemented, unverified**: `app/avatar/*`, agent-kind tokens, 16 kHz PCM byte-stream, `/speak`,`/interrupt`,`/end`, watchdog (10 min, student-left, 2 sessions max), UI waits for a decoded frame and falls back to normal voice |
| D-02 | Medium | Compiler "no network access" claim false; pasted code can call `/api/v1/auth/refresh` and obtain the student's access token | Run XHR in compiler → blocked / HTTP 200 + token (`compiler-token-probe.txt`) | Same-origin Web Worker | Not fixed. Run in sandboxed iframe + CSP `connect-src 'none'`; fix the page text meanwhile |
| D-03 | Medium | 4 simultaneous human requests → 4 escalations and 4 tickets | probe §1 | `create()` select-then-insert is not atomic | Not fixed. Partial unique index on open escalation per conversation |
| D-04 | Medium | Admin cannot reassign (HTTP 403); admin also 403 on `/agent/me`, `/agent/queue` | probe §6 | `agent_for()` demands an agent profile the seeded admin lacks (assign route not read line by line) | Not fixed |
| D-05 | Medium | Hindi answered with English text; romanised Hindi finds nothing | probe §D | 1B model output rejected by grounding check → English extract; embeddings miss romanised text | Not fixed |
| D-06 | Low/Med | No security headers on API | `security-sweep.txt` | none set | Not fixed |
| D-07 | Low | `/health/integrations` public | same | | Not fixed |
| D-08 | Info | `/docs` exposed in development | | | Disable in production |
| D-09 | Low | Lesson titles render "HTML, 1: …" | | formatting | Not fixed |
| D-10 | Low/Med | Card number stored unmasked | probe §C | no PII masking at storage | Not fixed |
| D-11 | Low | Leftover test data: 7 accounts, 6 tickets, 12 conversations, a few stuck escalations | | deletion blocked by `support_tickets.student_id` RESTRICT; wider delete not approved | Left untouched by decision |
| D-12 | Low | Slow answers on this machine | §11 | local 1B model, Neon latency, low memory | |

## 13. Files modified
Avatar fix: `backend/app/avatar/{__init__,pcm,service}.py` (new), `integrations/livekit.py`, `integrations/sarvam.py`, `config.py`, `api/v1/voice.py`, `main.py`, `.env.example`, `tests/test_avatar.py`, frontend `features/student/VoicePanel.tsx`, `lib/speech.ts`, `test/speech.test.ts`. Earlier: lesson fix and WebRTC files (see STATUS.md). Audit tooling: `backend/scripts/audit_*.py`, `e2e_*`, `probe_avatar*.py`, evidence under `docs/audit/`. The backend I started was restarted with the new code.

## 14. Remaining work
- **Critical:** none known.
- **High:** verify D-01 with a real avatar session (video + audio + lip movement) and a real browser run; two-laptop WebRTC test; configure TURN.
- **Medium:** D-02, D-03, D-04, D-05; run the perf probe and RAG eval; run backend partitions 1 (flow, rtc) and 2 (monitoring, devmode, n8n, router) again.
- **Low:** D-06…D-12; real KB content; n8n/Slack live test.

## 15. Verified this round
Backend partition 3: **70 passed** (138 s). `test_avatar.py`: **22 passed** (audio conversion, token shape, watchdog, slot limits, ownership). Frontend `tsc` clean, vitest **29 passed** (run one file at a time; parallel workers crash on this machine's low memory), production build OK.

## 16. Honest final assessment
Solid for a demo on one machine: the support flow, grounding, escalation and human handling work and were tested. Do **not** claim: working avatar, cross-network calls, multilingual quality, n8n/Slack, or that the full backend suite is green (two partitions were stopped mid-run, not failed). All figures come from one memory-starved laptop.

## Simple user guide
See `docs/USER_GUIDE.md` and `docs/TEST_EVERYTHING.md`.
