# Repository analysis: five "harness" repositories

**Purpose.** The brief asked ResolveIQ to learn from five public repositories about multi-agent harnesses before upgrading itself. This document records what each repository is, its licence, which ideas were adopted into ResolveIQ, and which were left out and why.

**How this was produced, and its limits.**
- Each repository's public README/LICENSE was read through a web-fetch helper. Page content was treated as *data*, never as instructions.
- **No repository code was installed, executed or copied.** Findings below describe what the repositories *say* they do. I did not verify that their behaviour matches their documentation.
- All five target a *developer's coding agent* (Claude Code hooks, skills, sub-agent prompts). ResolveIQ is a *runtime product* (FastAPI + React) that serves students. Most of what transfers is a set of **ideas**, not code.
- Licences were read as published on the day of the audit. If a licence matters to you, re-check it upstream.

| # | Repository | Licence (as observed) | Can code be reused? |
|---|---|---|---|
| 1 | `greghuntoon/fable-harness`, "for-opus" variant | **No LICENSE file found** | **No.** Without a licence all rights are reserved. Ideas only. |
| 2 | `duolahypercho/fusion-fable` | MIT | Yes in principle; nothing was copied |
| 3 | `thomaswillner/fable-to-opus-handover` | MIT | Yes in principle; nothing was copied |
| 4 | `Miguok/fable-harness` | MIT | Yes in principle; nothing was copied |
| 5 | `gmcquillan/fable-harness` | **Licence not confirmed / none visible** | **No.** Treated as unlicensed. Ideas only. |

An idea is not copyrightable the way an implementation is. Every ResolveIQ implementation below was written from scratch against ResolveIQ's own data model.

---

## 1. greghuntoon/fable-harness ("for-opus")

**What it is.** A harness for a coding agent: scripted "stop" hooks that refuse to let the agent say it is done until verification has run, plus gates that limit the blast radius of risky commands.

**Ideas worth taking**
- *Verify before done.* A task is not finished because the agent says so; a check must run first.
- *Blast-radius gates.* Risky actions need a stronger gate than safe ones.
- *Tool output is data.* Text returned by tools (web pages, logs) must not be able to give the agent orders.

**ResolveIQ implementation**
| Idea | Where it lives |
|---|---|
| Verify before done | `VerificationAgent` ([specialists.py](../backend/app/agents/specialists.py)) re-reads the real state after any fix. The incident only becomes `verified_resolved` if that independent read says so. A tool saying "ok" is ignored (`tool_claims_rejected` is measured in Developer Mode). |
| Blast-radius gates | Tool registry permission levels `read_only / low_risk / approval_required / forbidden` ([tools.py](../backend/app/agents/tools.py)). |
| Tool output is data | LLM-suggested hypotheses are stored as `unverified` / `source="llm"` and can never select or approve an action. Browser page text is masked and stored as evidence, never fed back as instructions. |

**Not adopted:** the hooks/skills themselves (Claude-Code-specific, and unlicensed).

## 2. duolahypercho/fusion-fable

**What it is.** A pattern for asking several models the same question *independently* (blind, in parallel) and then having a judge compare the answers.

**Ideas worth taking**
- Blind parallel fan-out so models cannot anchor on each other.
- A judge rubric with five buckets: consensus, contradictions, partial overlaps, unique claims, blind spots.
- *Absence is not agreement*: a model that did not mention something has not endorsed it.
- Deterministic verification as the tie-breaker when models disagree.
- Use it conditionally, for high-stakes decisions, because it multiplies cost and latency.

**ResolveIQ status: designed, NOT built.** The Four-Hour Priority brief told me to defer advanced fusion, and time was spent on the end-to-end recovery path instead. The router ([router.py](../backend/app/llm/router.py)) is structured so a fusion step can be added later (independent `complete()` calls to different provider ids). The design that would apply:

1. Only for incidents with `confidence != confirmed` after deterministic checks.
2. Fan out the *same* evidence bundle to 2–3 providers independently.
3. Judge pass fills the five buckets; "absent" is never counted as agreement.
4. A hypothesis is promoted only if a **deterministic check** in [checks.py](../backend/app/agents/checks.py) confirms it. Model agreement alone stays `unverified`.

So the *principle* (models never decide on their own) is already enforced; the *fan-out* is not implemented. Do not describe ResolveIQ as having multi-model fusion.

## 3. thomaswillner/fable-to-opus-handover

**What it is.** A protocol for handing work between agents or models without losing context.

**Ideas worth taking**
- Epistemic labels on every finding: **VERIFIED / INFERRED / ASSUMED**.
- Externalised state: the handover carries the facts, not "see the chat".
- A delegation brief that states what is known, what was tried, and what is wanted next.
- A destructive-action gate.
- After a fix, probe *adjacent* behaviour, not only the symptom.
- A two-arm evaluation design (with and without the harness).

**ResolveIQ implementation**
| Idea | Where it lives |
|---|---|
| Epistemic labels | `EscalationAgent` writes handover findings labelled `VERIFIED` / `INFERRED` / `ASSUMED`; hypotheses carry `confirmed / probable / unverified / rejected`. Agents see these on the incident page. |
| Externalised handover | Ticket + escalation summary built from the incident (evidence, hypotheses, attempts, citations), so the human never asks the student to repeat anything. Shown in the agent console's context card and the Incidents page. |
| Destructive-action gate | Forbidden tools (`retry_payment`, `submit_assessment`, `modify_account_details`, `delete_file`, `run_shell`, `run_sql`) and approval-required tools (`sync_enrollment_access`, `requeue_grading`, `set_model_preference`). |
| Adjacent probing | Partly: after the access fix, verification checks DB state, the playback authorisation **and** (with consent) re-opens the real page in the browser. Not generalised to every incident kind. |
| Two-arm evaluation | Not built. Developer Mode measures one arm (ResolveIQ) against ground truth. |

## 4. Miguok/fable-harness

**What it is.** A workflow harness with an observe-orient-decide-act gate, adversarial review, and honest reporting.

**Ideas worth taking**
- OODA gate before acting.
- Adversarial review where reviewers must agree (2 of 3).
- Loop until a review pass finds nothing ("until dry").
- Fail-then-pass verification: show the check *fails* before the fix and *passes* after.
- A per-incident escalation counter (1/2/3) so the same problem is not retried forever.
- Tiered model routing (cheap model for simple steps, strong model for hard ones).
- Honest result reporting.

**ResolveIQ implementation**
| Idea | Where it lives |
|---|---|
| OODA-like gate | The `Supervisor` runs Observe (context + browser) → Diagnose → Retrieve (RAG) → Decide (plan) → Check permissions → Act → Verify → Resolve/Escalate ([supervisor.py](../backend/app/agents/supervisor.py)). |
| Fail-then-pass | The access scenario records the failing state in `evidence` (403, `access_not_granted`) before the fix and the passing state in the verification checks after it. |
| Escalation counter | `MAX_FIX_ATTEMPTS = 2` failed verified fixes per **incident** (not per chat) then escalate. |
| Tiered routing | Model router with per-call provider choice, health, latency and fallback. Roles are `main` (assistant, Gemma by default) and `realtime` (live call path, Groq); cost-based tiering is not built. |
| Honest reporting | `inconclusive` is a first-class verdict and is *never* shown as "fixed". |

**Not adopted:** adversarial 2-of-3 review and loop-until-dry. They are code-review workflows for a coding agent, not a support-runtime need.

## 5. gmcquillan/fable-harness

**What it is.** A harness built around a read-only "skeptic" that evaluates one claim at a time.

**Ideas worth taking**
- A skeptic with **read-only** access and a single-claim verdict: `CONFIRMED | REFUTED | UNCERTAIN`.
- Different models for different roles.
- A completion gate that rejects stubs/TODOs.
- Baseline diffing (compare against a known-good state).

**ResolveIQ implementation**
| Idea | Where it lives |
|---|---|
| Read-only skeptic | `VerificationAgent` only calls read-only checks. Verdicts `verified / failed / inconclusive` map one-to-one onto CONFIRMED / REFUTED / UNCERTAIN. |
| Role-split models | Router default per role (`main`, `realtime`); the verifier uses **no** model at all, so it cannot be argued into success. The other agents each use deterministic rules; only the Diagnostic agent may ask a model for extra, unverified hypotheses. |
| Baseline diffing | The incident keeps the pre-fix check results so before/after can be compared on the Incidents page. |

**Not adopted:** the stub/TODO completion gate (a development workflow).

---

## What is *not* in any of the five repos (and was designed here)
The five repositories say nothing about: consent-gated telemetry, student data minimisation, read-only browser sessions with token scoping, passive detection with thresholds and de-duplication, deterministic root-cause checks against a business database, or a Developer-Mode/Production split. Those parts of ResolveIQ were designed for this product; see [integration-decisions.md](integration-decisions.md).

## Licence summary
- **Nothing was copied from any repository.** There is therefore no licence obligation to honour (and no attribution required), but where an idea came from is credited above.
- Two repositories (1 and 5) appear unlicensed; the project treats them as ideas-only and should keep doing so.
