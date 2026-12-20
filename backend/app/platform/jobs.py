"""Background work for the demo website: resume generation and mock-test grading.

Both are real asynchronous server jobs (a worker thread with its own DB session), so a job that never finishes
- for example because the server restarted mid-run - is a genuine, observable failure that the monitor can detect
from state alone, without the browser reporting anything."""
from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from datetime import datetime, timezone

from app.db.models import ResumeJob, TestAttempt
from app.db.session import SessionLocal
from app.platform import quiz

log = logging.getLogger(__name__)
WORK_SECONDS = 1.5   # small, fixed delay so "queued -> processing -> done" is observable in the UI


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ resume
def build_resume(p: dict) -> dict:
    name = (p.get("name") or "").strip()
    if not name:
        raise ValueError("A name is required to generate a resume")
    lines = [name.upper(), " | ".join(x for x in [p.get("email"), p.get("phone"), p.get("location")] if x), ""]
    if p.get("summary"):
        lines += ["SUMMARY", p["summary"], ""]
    if p.get("skills"):
        lines += ["SKILLS", ", ".join(p["skills"]), ""]
    for title, key in (("EXPERIENCE", "experience"), ("PROJECTS", "projects"), ("EDUCATION", "education")):
        items = p.get(key) or []
        if items:
            lines.append(title)
            lines += [f"- {i}" for i in items]
            lines.append("")
    text = "\n".join(lines).strip()
    return {"text": text, "words": len(text.split()), "sections": [s for s in ("SUMMARY", "SKILLS", "EXPERIENCE", "PROJECTS", "EDUCATION") if s in text]}


def _run_resume(job_id: uuid.UUID, delay: float = WORK_SECONDS) -> None:
    with SessionLocal() as db:
        job = db.get(ResumeJob, job_id)
        if not job:
            return
        job.status, job.started_at = "processing", _now()
        db.commit()
        time.sleep(delay)
        try:
            job.result = build_resume(job.payload)
            job.status, job.error = "done", None
        except Exception as e:  # noqa: BLE001 - surfaced to the student as a failed job
            job.status, job.error = "failed", str(e)[:300]
        job.finished_at = _now()
        db.commit()


def start_resume(job_id: uuid.UUID, *, inline: bool = False) -> None:
    if inline:
        _run_resume(job_id, 0)
    else:
        threading.Thread(target=_run_resume, args=(job_id,), daemon=True, name=f"resume-{job_id}").start()


# ------------------------------------------------------------------ grading
def grade(attempt: TestAttempt) -> tuple[int, int]:
    """Score of the attempt's CURRENT answers (used as an independent re-computation by tests and the Developer Mode ground truth)."""
    return quiz.score_answers(attempt.test_code, attempt.answers)


def _run_grading(attempt_id: uuid.UUID, delay: float = WORK_SECONDS) -> None:
    """The real grading step lives in app.platform.quiz: it grades the frozen submission once, under a row lock, records an audit trail
    and, if anything fails, opens an incident and starts the automatic investigation."""
    quiz.grade_attempt(attempt_id, delay)


def start_grading(attempt_id: uuid.UUID, *, inline: bool = False) -> None:
    if inline:
        _run_grading(attempt_id, 0)
    else:
        threading.Thread(target=_run_grading, args=(attempt_id,), daemon=True, name=f"grade-{attempt_id}").start()


# ------------------------------------------------------------------ ATS (deterministic)
_STOP = set("a an the and or of to in for with on at by from is are be as that this will you your our we their it they have has had can may "
            "etc using use work working experience ability strong knowledge skills role team years year".split())


def _terms(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-zA-Z][a-zA-Z+#.]{1,}", text.lower()) if w not in _STOP and len(w) > 2}


def ats_check(resume_text: str, job_description: str) -> dict:
    r, j = _terms(resume_text), _terms(job_description)
    matched = sorted(j & r)
    missing = sorted(j - r)
    coverage = (len(matched) / len(j)) if j else 0.0
    has_email = bool(re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", resume_text))
    has_phone = bool(re.search(r"(\+?\d[\s-]?){10,}", resume_text))
    sections = [s for s in ("summary", "skills", "experience", "projects", "education") if s in resume_text.lower()]
    words = len(resume_text.split())
    score = round(55 * coverage + 15 * has_email + 10 * has_phone + 4 * len(sections) + (10 if 150 <= words <= 900 else 0))
    tips = []
    if not has_email: tips.append("Add a professional email address.")
    if not has_phone: tips.append("Add a phone number.")
    if len(sections) < 4: tips.append("Include clear Summary, Skills, Experience/Projects and Education sections.")
    if words < 150: tips.append("Your resume is short; add measurable project or experience details.")
    if words > 900: tips.append("Your resume is long; keep it to one or two pages.")
    if missing: tips.append("Consider where honestly relevant: " + ", ".join(missing[:8]))
    return {"score": min(100, score), "matched": matched[:40], "missing": missing[:40], "sections": sections, "words": words, "tips": tips,
            "method": "Deterministic keyword and structure check (not a real employer ATS)"}
