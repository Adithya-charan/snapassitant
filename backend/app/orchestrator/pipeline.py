"""ResolveIQ orchestrator. Each stage is small and testable; critical decisions are deterministic.

validate -> language -> intent -> context -> issue -> ledger update -> retrieval -> generation
-> grounding -> state update -> decision (ANSWER | CLARIFY | ESCALATE | RESOLVED | CHAT)."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Conversation, KbGap, KnowledgeChunk, KnowledgeDocument, Message, User
from app.llm.client import LLMError, chat
from app.llm.router import last_call
from app.memory import ledger
from app.memory.lexicon import FAILED, HUMAN, SENSITIVE, SUCCESS, is_frustrated
from app.orchestrator import investigate
from app.orchestrator.templates import t
from app.platform.adapter import AccountSnapshot, SimulatedPlatform
from app.rag import grounding
from app.rag.embeddings import EmbeddingError
from app.rag.retriever import Retrieved, retrieve

log = logging.getLogger("resolveiq.pipeline")

MAX_LEN = 2000
MAX_FAILED_BEFORE_ESCALATION = 3
PROBLEM_RX = re.compile(r"\b(not|can'?t|cannot|unable|fail(ed|s)?|error|issue|problem|stuck|missing|won'?t|doesn'?t|isn'?t|no access|still|nahi|नहीं|లేదు)\b", re.I)
SMALLTALK_RX = re.compile(r"^\s*(hi|hello|hey|hii+|namaste|namaskaram|good (morning|afternoon|evening)|thanks?|thank you|ok(ay)?|bye)\W*$", re.I)
PLAYBOOK_CATEGORIES = {"course_access", "login"}


@dataclass
class Reply:
    text: str
    decision: str                       # ANSWER | CLARIFY | ESCALATE | RESOLVED | CHAT
    sources: list[dict] = field(default_factory=list)
    step: dict | None = None
    escalation_reason: str | None = None
    meta: dict = field(default_factory=dict)


def detect_language(text: str) -> str:
    if re.search(r"[\u0C00-\u0C7F]", text):
        return "te"
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    return "en"


def _step_title(heading_path: str) -> str:
    last = heading_path.split(" > ")[-1]
    return re.sub(r"^Step \d+:\s*", "", last)


def _playbook_steps(db: Session, doc_id) -> list[KnowledgeChunk]:
    rows = list(db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id == doc_id,
                                                        KnowledgeChunk.step_id.is_not(None)).order_by(KnowledgeChunk.ordinal)))
    return rows if len(rows) >= 3 else []


def _playbook_doc_for(db: Session, category: str | None, retrieved: list[Retrieved]):
    for r in retrieved:  # a retrieved step chunk points at its playbook
        if r.step_id:
            ch = db.get(KnowledgeChunk, r.chunk_id)
            if ch and _playbook_steps(db, ch.document_id):
                return ch.document_id
    if category in PLAYBOOK_CATEGORIES:
        for d in db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.category == category)):
            if _playbook_steps(db, d.id):
                return d.id
    return None


def _human_list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _account_line(lang: str, snap: AccountSnapshot | None) -> str | None:
    if snap is None or snap.payment_status is None:
        return None
    kw = {"amount": snap.amount_inr, "course": snap.course_code}
    if snap.payment_status == "pending":
        return t(lang, "account_pending", **kw)
    if snap.payment_status == "failed":
        return t(lang, "account_failed", **kw)
    if snap.access_status == "active":
        return t(lang, "account_active", **kw)
    return t(lang, "account_ok_unassigned", **kw)


FEATURE_HINT = {"lesson": "video lesson playback", "course": "course access enrollment", "mock-test": "mock test assessment submission",
                "resume": "resume builder ATS", "mock-interview": "mock interview microphone", "snappie": "Snappie AI assistant",
                "compiler": "online compiler", "login": "login", "payment": "payment"}


def _llm_answer(question: str, chunks: list[Retrieved], lang: str, avoid: list[str], llm_role: str = "main",
                selection: str | None = None) -> str | None:
    ctx = "\n\n".join(f"[{i}] ({c.doc_title} > {c.heading_path})\n{c.text}" for i, c in enumerate(chunks, 1))
    langname = {"en": "English", "hi": "Hindi", "te": "Telugu"}[lang]
    system = (
        "You are ResolveIQ, Techsnap's support assistant. Answer ONLY using the numbered context below. "
        "If the context does not answer the question, reply exactly: I don't have that information. "
        "Be concise (at most 4 sentences). Cite sources like [1]. Never invent numbers, prices, dates or policies."
        + (f" The student already tried and it failed: {', '.join(avoid)}. Do not suggest those again." if avoid else "")
        + f" Reply in {langname}."
    )
    try:
        return chat([{"role": "system", "content": system},
                     {"role": "user", "content": f"Context:\n{ctx}\n\nQuestion: {question}"}], role=llm_role, selection=selection, temperature=0.1, max_tokens=600 if llm_role == "realtime" else 350)
    except LLMError as e:
        log.warning("LLM unavailable, using extractive fallback: %s", e)
        return None


def _extractive(chunks: list[Retrieved]) -> str:
    top = chunks[0]
    body = top.text if len(top.text) <= 600 else top.text[:600].rsplit(" ", 1)[0] + "…"
    return f"From the Techsnap help article “{top.doc_title}” — {top.heading_path.split(' > ')[-1]}:\n{body}"


def handle_turn(db: Session, conv: Conversation, user: User, raw_text: str, *, llm_role: str = "main", modality: str = "text",
                selection: str | None = None, page_context: dict | None = None) -> Reply:
    text = (raw_text or "").strip()
    lang = conv.language or "en"
    if not text or len(text) > MAX_LEN or "\x00" in text:
        return Reply(t(lang, "invalid"), "CLARIFY")
    detected = detect_language(text)
    if detected != "en" or lang == "en":
        lang = detected
    conv.language = lang

    stu_msg = Message(conversation_id=conv.id, role="student", content=text, lang=lang, modality=modality,
                      meta={"page": page_context} if page_context else None)
    db.add(stu_msg)
    db.flush()

    def finish(reply: Reply) -> Reply:
        db.add(Message(conversation_id=conv.id, role="assistant", content=reply.text, lang=lang, modality=modality,
                       sources=reply.sources or None, meta={"decision": reply.decision, "step": reply.step,
                                                            "escalation_reason": reply.escalation_reason, **reply.meta}))
        conv.last_message_at = stu_msg.created_at
        db.flush()
        return reply

    issue = ledger.get_active_issue(db, conv)

    # ---- deterministic intents -------------------------------------------------------------
    if HUMAN.search(text):
        if issue:
            ledger.close(issue, "escalated")
        return finish(Reply(t(lang, "escalate"), "ESCALATE", escalation_reason="user_request"))
    if SENSITIVE.search(text):
        if issue:
            ledger.close(issue, "escalated")
        return finish(Reply(t(lang, "escalate"), "ESCALATE", escalation_reason="sensitive"))
    if SMALLTALK_RX.match(text) and not (issue and ledger.pending_suggestion(db, issue)):
        return finish(Reply(t(lang, "greet"), "CHAT"))

    # ---- evidence-based investigation of the page the student is on (not a knowledge-base question) ------------
    inv = investigate.investigate(db, user, text, page_context)
    if inv:
        body, meta = inv
        return finish(Reply(body, "ANSWER", meta=meta))

    # ---- issue + ledger update ---------------------------------------------------------------
    failed_phrase = bool(FAILED.search(text))
    success_phrase = bool(SUCCESS.search(text)) and not failed_phrase
    is_new = issue is None
    if issue is None:
        issue = ledger.new_issue(db, conv, text, None)
    issue.status = "troubleshooting"
    if is_frustrated(text):
        issue.frustration_level = min(3, issue.frustration_level + 1)

    playbook_id = (issue.facts or {}).get("playbook_doc_id")
    steps_by_id: dict[str, KnowledgeChunk] = {}
    if playbook_id:
        steps_by_id = {c.step_id: c for c in _playbook_steps(db, playbook_id)}

    ack_lines: list[str] = []
    if not is_new:
        pending = ledger.pending_suggestion(db, issue)
        named = ledger.mentioned_steps(text, set(steps_by_id)) if steps_by_id else []
        if success_phrase and pending:
            ledger.record(db, issue, pending.step_id, pending.step_text, "succeeded", message_id=stu_msg.id)
            ledger.close(issue, "resolved")
            return finish(Reply(t(lang, "resolved"), "RESOLVED"))
        if failed_phrase or named:
            marked: list[str] = []
            for sid in named:
                a = ledger.record(db, issue, sid, _step_title(steps_by_id[sid].heading_path), "failed", user_reported=True, message_id=stu_msg.id)
                marked.append(_step_title(steps_by_id[sid].heading_path))
            if pending and failed_phrase and pending.step_id not in named:
                ledger.record(db, issue, pending.step_id, pending.step_text, "failed", message_id=stu_msg.id)
                marked.append(pending.step_text)
            if marked:
                ack_lines.append(t(lang, "ack_failed" if (pending and failed_phrase) else "ack_tried",
                                   steps=_human_list([m.lower() for m in marked]), it="it" if len(marked) == 1 else "them"))

    # ---- retrieval --------------------------------------------------------------------------
    db.commit()  # don't hold a transaction open across slow embedding/LLM calls
    original = (issue.facts or {}).get("original_problem", text)
    # Only treat a message as a follow-up (and merge in the original problem) when troubleshooting is under way.
    has_history = (not is_new) and bool(ledger.attempts(db, issue))
    query = original + " " + text if (has_history and (len(text.split()) < 8 or failed_phrase)) else text
    hint = FEATURE_HINT.get((page_context or {}).get("feature", ""), "")
    if hint and not has_history and len(text.split()) < 12:
        query = f"{hint}: {text}"  # short, vague complaint: the page the student is on is the missing context
    excl = ledger.tried_ids(db, issue)
    try:
        retrieved_all = retrieve(db, query, top_k=8)  # one retrieval; failed steps are filtered below
        retrieved = [r for r in retrieved_all if not (r.step_id and r.step_id in excl)][:5]
    except EmbeddingError as e:
        log.error("retrieval failed: %s", e)
        return finish(Reply(t(lang, "escalate"), "ESCALATE", escalation_reason="system_error", meta={"error": "retrieval_unavailable"}))

    if retrieved_all and not issue.category:
        issue.category = retrieved_all[0].category
        issue.title = original[:200]

    # first-message volunteered steps need the playbook; resolve it now
    problem_like = bool(PROBLEM_RX.search(text)) or failed_phrase
    pb_id = playbook_id
    if not pb_id and problem_like:
        pb_id = _playbook_doc_for(db, issue.category, retrieved_all)
        if pb_id:
            ledger.set_fact(issue, playbook_doc_id=str(pb_id))
            steps_by_id = {c.step_id: c for c in _playbook_steps(db, pb_id)}
            if is_new:
                named = ledger.mentioned_steps(text, set(steps_by_id))
                if named:
                    for sid in named:
                        ledger.record(db, issue, sid, _step_title(steps_by_id[sid].heading_path), "failed", user_reported=True, message_id=stu_msg.id)
                    titles = [_step_title(steps_by_id[s].heading_path).lower() for s in named]
                    ack_lines.append(t(lang, "ack_tried", steps=_human_list(titles), it="it" if len(titles) == 1 else "them"))

    # ---- deterministic account check ----------------------------------------------------------
    account_line = None
    snap = SimulatedPlatform(db).snapshot(user.techsnap_student_ref)
    if snap and issue.category in ("course_access", "payments"):
        ledger.set_fact(issue, account=snap.as_facts())
        account_line = _account_line(lang, snap)
        if snap.payment_status in ("pending", "failed"):
            kb_hit = retrieve(db, "payment pending" if snap.payment_status == "pending" else "money debited but payment failed", top_k=1)
            parts = ack_lines + [account_line] + ([kb_hit[0].text] if kb_hit else [])
            return finish(Reply("\n\n".join(parts), "ANSWER", sources=[k.source() for k in kb_hit], meta={"account": snap.as_facts()}))
    elif issue.category in ("course_access", "payments") and not snap:
        account_line = t(lang, "no_account")

    failed_now = ledger.failed_ids(db, issue)
    frustrated = issue.frustration_level > 0 or len(failed_now) >= 2
    prefix = ([t(lang, "empathy")] if frustrated and ack_lines else []) + ack_lines

    if len(failed_now) >= MAX_FAILED_BEFORE_ESCALATION:
        ledger.close(issue, "escalated")
        return finish(Reply("\n\n".join(prefix + [t(lang, "escalate_repeated")]), "ESCALATE", escalation_reason="repeated_failures"))

    # ---- playbook path: next unattempted step ---------------------------------------------------
    if pb_id and problem_like:
        done = ledger.tried_ids(db, issue)
        remaining = [c for c in _playbook_steps(db, pb_id) if c.step_id not in done and not c.step_id.endswith("-escalate")]
        if not remaining:
            ledger.close(issue, "escalated")
            return finish(Reply("\n\n".join(prefix + [t(lang, "escalate_exhausted")]), "ESCALATE", escalation_reason="playbook_exhausted"))
        nxt = remaining[0]
        title = _step_title(nxt.heading_path)
        ledger.record(db, issue, nxt.step_id, title, "suggested", chunk_id=str(nxt.id))
        src = {"chunk_id": str(nxt.id), "title": db.get(KnowledgeDocument, nxt.document_id).title,
               "section": nxt.heading_path, "category": issue.category, "sample": True}
        body = "\n\n".join(prefix + ([account_line] if account_line and is_new else []) +
                           [f"{t(lang, 'next_step')}\n**{title}** — {nxt.text}"])
        return finish(Reply(body, "ANSWER", sources=[src], step={"step_id": nxt.step_id, "title": title, "text": nxt.text}))

    # ---- grounded Q&A path ------------------------------------------------------------------------
    if not retrieved:
        facts = issue.facts or {}
        n = int(facts.get("no_match_count", 0)) + 1
        ledger.set_fact(issue, no_match_count=n)
        db.add(KbGap(query=text[:500], reason="no_retrieval"))
        if n >= 2:
            ledger.close(issue, "escalated")
            return finish(Reply("\n\n".join(prefix + [t(lang, "no_info"), t(lang, "escalate")]), "ESCALATE", escalation_reason="no_kb_match"))
        return finish(Reply("\n\n".join(prefix + [t(lang, "no_info"), t(lang, "clarify")]), "CLARIFY"))

    db.commit()
    avoid = [_step_title(a.step_text) for a in ledger.attempts(db, issue) if a.outcome == "failed"]
    raw = _llm_answer(query, retrieved, lang, avoid, llm_role, selection)
    g = grounding.check(raw, [c.text for c in retrieved], query) if raw else grounding.Grounding(False, "llm_unavailable")
    if g.ok:
        answer, used = raw, retrieved
    else:
        log.info("grounding rejected LLM answer (%s); using extractive answer", g.reason)
        if g.reason == "model_abstained":
            db.add(KbGap(query=text[:500], reason="ungrounded"))
        answer, used = _extractive(retrieved), retrieved[:1]
    ledger.set_fact(issue, no_match_count=0)
    return finish(Reply("\n\n".join(prefix + [answer]), "ANSWER", sources=[c.source() for c in used],
                        meta={"grounding": "llm_ok" if g.ok else f"extractive:{g.reason}", "llm": last_call() if raw else None}))
