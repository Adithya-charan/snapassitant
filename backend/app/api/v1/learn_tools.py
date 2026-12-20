"""Interactive demo features: mock tests, resume builder + ATS, interview practice, Snappie AI."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rate_limit import limiter
from app.db.models import ResumeJob, TestAttempt, User
from app.db.session import get_db
from app.deps import current_user
from app.llm import router as llm
from app.platform import catalog as cat
from app.platform import jobs

router = APIRouter(prefix="/platform", tags=["platform (demo)"])


# ------------------------------------------------------------------ mock tests
def _attempt_out(a: TestAttempt, with_review: bool = False) -> dict:
    t = cat.TEST_BY_CODE[a.test_code]
    out = {"id": str(a.id), "code": a.test_code, "title": t["title"], "minutes": t["minutes"], "status": a.status, "answers": a.answers,
           "score": a.score, "total": a.total, "started_at": a.created_at, "submit_requested_at": a.submit_requested_at,
           "submitted_at": a.submitted_at,
           "questions": [{"q": q["q"], "options": q["options"]} for q in t["questions"]]}
    if with_review and a.status == "submitted":
        out["review"] = [{"correct": q["answer"], "yours": a.answers.get(str(i))} for i, q in enumerate(t["questions"])]
    return out


def _own_attempt(db: Session, attempt_id: uuid.UUID, user: User) -> TestAttempt:
    a = db.get(TestAttempt, attempt_id)
    if not a or a.user_id != user.id:
        raise HTTPException(404, "Attempt not found")
    return a


@router.post("/tests/{code}/start", status_code=201)
def start_test(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if code not in cat.TEST_BY_CODE:
        raise HTTPException(404, "Test not found")
    a = db.scalar(select(TestAttempt).where(TestAttempt.user_id == user.id, TestAttempt.test_code == code,
                                            TestAttempt.status == "in_progress").order_by(TestAttempt.created_at.desc()))
    if not a:
        a = TestAttempt(user_id=user.id, test_code=code)
        db.add(a)
        db.commit()
    return _attempt_out(a)


class AnswersIn(BaseModel):
    answers: dict[str, int]


@router.put("/attempts/{attempt_id}/answers")
def save_answers(attempt_id: uuid.UUID, body: AnswersIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    a = _own_attempt(db, attempt_id, user)
    if a.status != "in_progress":
        raise HTTPException(409, "This attempt has already been submitted.")
    n = len(cat.TEST_BY_CODE[a.test_code]["questions"])
    a.answers = {k: v for k, v in body.answers.items() if k.isdigit() and int(k) < n and 0 <= v < 4}
    db.commit()
    return {"saved": len(a.answers)}


@router.post("/attempts/{attempt_id}/submit", status_code=202)
@limiter.limit("10/minute")
def submit_attempt(request: Request, attempt_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Idempotent: a second submit never re-grades or changes answers."""
    a = _own_attempt(db, attempt_id, user)
    if a.status == "in_progress":
        a.status, a.submit_requested_at = "submitting", datetime.now(timezone.utc)
        db.commit()
        jobs.start_grading(a.id)
    return _attempt_out(a, True)


@router.get("/attempts/{attempt_id}")
def get_attempt(attempt_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _attempt_out(_own_attempt(db, attempt_id, user), True)


# ------------------------------------------------------------------ resume builder + ATS
class ResumeIn(BaseModel):
    name: str = Field(default="", max_length=120)
    email: str = Field(default="", max_length=160)
    phone: str = Field(default="", max_length=40)
    location: str = Field(default="", max_length=80)
    summary: str = Field(default="", max_length=800)
    skills: list[str] = Field(default_factory=list, max_length=40)
    experience: list[str] = Field(default_factory=list, max_length=20)
    projects: list[str] = Field(default_factory=list, max_length=20)
    education: list[str] = Field(default_factory=list, max_length=10)


def _job_out(j: ResumeJob) -> dict:
    return {"id": str(j.id), "status": j.status, "result": j.result, "error": j.error, "attempts": j.attempts,
            "created_at": j.created_at, "started_at": j.started_at, "finished_at": j.finished_at}


@router.post("/resume/generate", status_code=202)
@limiter.limit("10/minute")
def resume_generate(request: Request, body: ResumeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    j = ResumeJob(user_id=user.id, payload=body.model_dump())
    db.add(j)
    db.commit()
    jobs.start_resume(j.id)
    return _job_out(j)


@router.get("/resume/jobs/{job_id}")
def resume_job(job_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    j = db.get(ResumeJob, job_id)
    if not j or j.user_id != user.id:
        raise HTTPException(404, "Job not found")
    return _job_out(j)


class AtsIn(BaseModel):
    resume_text: str = Field(min_length=20, max_length=20000)
    job_description: str = Field(min_length=20, max_length=8000)


@router.post("/resume/ats")
@limiter.limit("30/minute")
def resume_ats(request: Request, body: AtsIn, user: User = Depends(current_user)):
    return jobs.ats_check(body.resume_text, body.job_description)


# ------------------------------------------------------------------ interview practice
@router.get("/interview/topics")
def interview_topics():
    return {"items": [{"topic": t, "questions": [{"index": i, "q": q} for i, (q, _) in enumerate(qs)]} for t, qs in cat.INTERVIEW_TOPICS.items()]}


class InterviewIn(BaseModel):
    topic: str
    index: int = Field(ge=0)
    answer: str = Field(min_length=1, max_length=4000)


class Feedback(BaseModel):
    score: int = Field(ge=0, le=10)
    strengths: list[str] = Field(max_length=4)
    improvements: list[str] = Field(max_length=4)


def _rubric(answer: str, points: list[str]) -> Feedback:
    words = set(re.findall(r"[a-z]{3,}", answer.lower()))
    hit, miss = [], []
    for p in points:
        pw = set(re.findall(r"[a-z]{4,}", p.lower())) or {p.lower()}
        (hit if len(pw & words) / len(pw) >= 0.4 else miss).append(p)
    score = round(10 * len(hit) / max(1, len(points)))
    if len(answer.split()) < 15:
        score = max(0, score - 2)
    return Feedback(score=score, strengths=[f"Covered: {p}" for p in hit][:4], improvements=[f"Mention: {p}" for p in miss][:4])


@router.post("/interview/evaluate")
@limiter.limit("20/minute")
def interview_evaluate(request: Request, body: InterviewIn, user: User = Depends(current_user)):
    qs = cat.INTERVIEW_TOPICS.get(body.topic)
    if not qs or body.index >= len(qs):
        raise HTTPException(404, "Question not found")
    question, points = qs[body.index]
    rub = _rubric(body.answer, points)
    try:
        res = llm.complete([
            {"role": "system", "content": "You are an interview coach. Score the candidate answer 0-10 against the key points. "
             "Reply ONLY with JSON: {\"score\": int, \"strengths\": [str], \"improvements\": [str]} (max 3 items each, short)."},
            {"role": "user", "content": f"Question: {question}\nKey points: {'; '.join(points)}\nCandidate answer: {body.answer}"}],
            selection=user.model_pref, schema=Feedback, max_tokens=300, timeout=60)
        fb, source, model = res.parsed, "ai", res.info()
    except llm.LLMError:
        fb, source, model = rub, "rubric", None   # honest fallback, labelled in the response
    return {"question": question, "score": fb.score, "strengths": fb.strengths, "improvements": fb.improvements,
            "key_points": points, "source": source, "model": model}


# ------------------------------------------------------------------ Snappie AI (general learning assistant)
class SnappieIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[dict] = Field(default_factory=list, max_length=12)


@router.post("/snappie/chat")
@limiter.limit("20/minute")
def snappie(request: Request, body: SnappieIn, user: User = Depends(current_user)):
    hist = [{"role": h.get("role") if h.get("role") in ("user", "assistant") else "user", "content": str(h.get("content", ""))[:1500]} for h in body.history[-8:]]
    msgs = [{"role": "system", "content": "You are Snappie, a friendly coding and career tutor in a DEMO learning app. Give short, correct, practical "
             "answers with small examples. If unsure, say so. Do not claim to be a real Techsnap product."}, *hist, {"role": "user", "content": body.message}]
    try:
        res = llm.complete(msgs, selection=user.model_pref, max_tokens=500, timeout=90)
    except llm.LLMError as e:
        raise HTTPException(503, detail={"code": "AI_UNAVAILABLE", "message": "Snappie couldn't reach an AI model right now.", "reason": str(e)[:160]})
    return {"reply": res.text, "model": res.info()}
