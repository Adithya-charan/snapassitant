"""The lesson-video investigation: the assistant looks at real application state instead of refusing, says only what it verified,
and leaves ordinary knowledge-base questions on the grounded RAG path.

Pure-function tests need no database; the integration tests run against the dev DB (they register throwaway students and clean up)."""
import uuid

import pytest
from sqlalchemy import delete, select

from app.agents import tools
from app.core.rate_limit import limiter
from app.db.models import ToolAudit, User
from app.db.session import SessionLocal
from app.monitoring.sanitize import clean_facts, clean_page_context
from app.orchestrator import investigate
from app.platform import catalog as cat
from app.platform import media

API = "/api/v1"
QUESTION = "Why is every lesson showing the same demo video? Investigate the current lesson and tell me what is wrong."
LESSON_CTX = {"feature": "lesson", "path": "/learn/FULLSTACK-101/FULLSTACK-101-L1", "label": "FULLSTACK-101-L1",
              "facts": {"course": "FULLSTACK-101", "lesson": "FULLSTACK-101-L1", "lesson_title": "HTML, Getting started", "playback_state": "playing",
                        "stream_path": "/api/v1/platform/media/FULLSTACK-101-L1?t=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.signaturesignature",
                        "demo_video": True, "ready_state": 4, "network_state": 1, "paused": False, "position_s": 3, "duration_s": 20}}


# ---------------------------------------------------------------- no database needed
def test_trigger_only_on_investigation_requests():
    on_lesson = {"feature": "lesson"}
    assert investigate.wants_investigation(QUESTION, on_lesson)
    assert investigate.wants_investigation(QUESTION, {"feature": "home"})              # the "same demo clip" complaint is enough anywhere
    assert investigate.wants_investigation("Investigate why this video looks identical", on_lesson)
    assert investigate.wants_investigation("what is wrong with this lesson video?", on_lesson)
    # ordinary support questions and the existing troubleshooting flow must NOT be hijacked
    for q in ("My lesson video isn't playing", "How do I reset my password?", "When will my refund arrive?", "What does the Python course cover?",
              "I paid but can't open my course", "hello"):
        assert not investigate.wants_investigation(q, on_lesson), q
    assert not investigate.wants_investigation("What is wrong with my resume?", {"feature": "resume"})      # not about lessons/video


def test_page_facts_are_whitelisted_masked_and_token_free():
    ctx = clean_page_context({**LESSON_CTX, "facts": {**LESSON_CTX["facts"], "cookie": "secret", "lesson_title": "Mail me at a@b.com",
                                                      "playback_state": "exploding", "ready_state": "9", "error_code": "x"}})
    f = ctx["facts"]
    assert "t=" not in f["stream_path"] and "eyJ" not in f["stream_path"] and f["stream_path"] == "/platform/media/FULLSTACK-101-L1"
    assert "cookie" not in f and "playback_state" not in f and "error_code" not in f          # unknown key / bad enum / non-int dropped
    assert f["ready_state"] == 9 and "a@b.com" not in f["lesson_title"]
    assert clean_facts("nope") is None and clean_facts({}) is None


def test_every_lesson_resolves_to_one_demo_file():
    files = {media.asset_for(lid) for lid in cat.LESSON_INDEX}
    assert len(files) == 1 and all(media.is_demo(lid) for lid in cat.LESSON_INDEX)
    d = media.describe(media.asset_for("FULLSTACK-101-L1"))
    assert d["exists"] and d["size_bytes"] > 0 and len(d["sha256"]) == 64
    assert media.describe(media.ASSET.with_name("missing.mp4")) == {"exists": False, "size_bytes": 0, "sha256": None}


def _evidence(**kw):
    ev = {"lesson": {"id": "FULLSTACK-101-L1", "title": "HTML 1: Getting started", "minutes": 11, "preview": True, "course_code": "FULLSTACK-101",
                     "course_title": "Full-Stack", "lessons_in_course": 12},
          "access": {"allowed": True, "code": "PREVIEW", "message": "Free preview lesson"},
          "media": {"lessons_checked": 96, "courses": 8, "distinct_files": 1, "same_for_all": True, "demo_flag": True, "exists": True,
                    "size_bytes": 482_000, "sha256": "ab" * 32, "first_file": "demo-lesson.mp4"},
          "client": {"playback_state": "playing", "ready_state": 4, "stream_path": "/api/v1/platform/media/FULLSTACK-101-L1", "demo_video": True},
          "route": {"reported_lesson": "FULLSTACK-101-L1", "matches": True},
          "telemetry": {"consented": False, "events_15m": 0, "video_errors": 0, "buffering_events": 0, "api_errors": 0, "last_video_state": None}, "incidents": []}
    ev.update(kw)
    return ev


def test_diagnosis_for_the_demo_catalogue_is_evidence_based_and_honest():
    text, summary = investigate.compose(_evidence())
    assert "Verified by the server" in text and "Reported by your browser" in text
    assert "all 96 lessons in 8 courses stream the same file" in text            # a measured fact, not a guess
    assert "nothing is broken on your side" in text
    assert "cannot edit source code" in text and "asset_for" in text and "platform.py" in text     # actionable developer details
    assert "fixed it" not in text.lower() and summary["changed_anything"] is False and summary["same_file_for_all_lessons"] is True
    assert "http" not in text.lower()                                             # no invented URLs


def test_diagnosis_reports_other_causes_instead_of_forcing_the_demo_story():
    denied = _evidence(access={"allowed": False, "code": "PAYMENT_PENDING", "message": "Your payment is still being confirmed."})
    t1, s1 = investigate.compose(denied)
    assert "PAYMENT_PENDING" in t1 and "account/enrolment state problem" in t1 and "cannot edit source code" not in t1
    missing = _evidence(media={**_evidence()["media"], "exists": False})
    t2, _ = investigate.compose(missing)
    assert "missing on the server" in t2 and "cannot edit source code" not in t2
    broken = _evidence(client={"playback_state": "error", "error_code": 4, "ready_state": 0})
    t3, _ = investigate.compose(broken)
    assert "could not play the video file" in t3
    mismatch = _evidence(route={"reported_lesson": "OTHER-L9", "matches": False})
    assert "disagree" in investigate.compose(mismatch)[0]
    noctx = _evidence(client={}, lesson=None, access=None, route=None)
    t4, _ = investigate.compose(noctx)
    assert "could not tell which lesson" in t4 and "No player information was sent" in t4


# ---------------------------------------------------------------- against the real app + DB
def _register(client):
    email = f"t-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post(f"{API}/auth/register", json={"email": email, "name": "Lesson Tester", "password": "password123"})
    assert r.status_code == 201, r.text
    return email, {"Authorization": f"Bearer {r.json()['access_token']}"}, r.json()["user"]["id"]


def test_assistant_investigates_the_current_lesson(client, email):
    limiter.reset()
    em, h, uid = _register(client)
    try:
        cid = client.post(f"{API}/conversations", headers=h).json()["id"]
        r = client.post(f"{API}/conversations/{cid}/messages", json={"content": QUESTION, "page_context": LESSON_CTX}, headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        a = next(m for m in body["messages"] if m["role"] == "assistant")
        assert body["decision"] == "ANSWER" and not a["sources"]                     # evidence, not knowledge-base citations
        assert "I don't have that information" not in a["content"]
        assert "no matching" not in a["content"].lower()
        n = len(cat.LESSON_INDEX)
        assert f"all {n} lessons in {len(cat.COURSES)} courses stream the same file" in a["content"]        # measured, not guessed
        assert "same file" in a["content"] and "FULLSTACK-101-L1" in a["content"]
        assert "Player: player state **playing**" in a["content"]                    # the browser's report is labelled as reported
        assert "eyJ" not in a["content"] and "t=" not in a["content"]                # the signed token never reaches the reply
        inv = a["meta"]["investigation"]
        assert inv["kind"] == "lesson_investigation" and inv["changed_anything"] is False and inv["same_file_for_all_lessons"] is True
        # the page's facts were stored sanitised with the student's message
        sm = client.get(f"{API}/conversations/{cid}", headers=h).json()["messages"]
        stu = next(m for m in sm if m["role"] == "student")
        assert "t=" not in str(stu["meta"]) and stu["meta"]["page"]["facts"]["lesson"] == "FULLSTACK-101-L1"
        # the read-only tool call is on the audit trail, attributed to this student, with no incident attached
        with SessionLocal() as db:
            rows = list(db.scalars(select(ToolAudit).where(ToolAudit.user_id == uuid.UUID(uid), ToolAudit.tool == "inspect_lesson_playback")))
            assert len(rows) == 1 and rows[0].status == "ok" and rows[0].permission == "read_only" and rows[0].incident_id is None and rows[0].actor == "assistant"
            assert "eyJ" not in str(rows[0].input) and "stream_path" not in str(rows[0].input)
    finally:
        with SessionLocal() as db:
            db.execute(delete(User).where(User.email == em))
            db.commit()


def test_ordinary_questions_stay_on_the_grounded_path_and_unsafe_tools_are_refused(client):
    limiter.reset()
    em, h, uid = _register(client)
    try:
        cid = client.post(f"{API}/conversations", headers=h).json()["id"]
        r = client.post(f"{API}/conversations/{cid}/messages", json={"content": "How can I reset my password?", "page_context": LESSON_CTX}, headers=h).json()
        a = next(m for m in r["messages"] if m["role"] == "assistant")
        assert "investigation" not in (a["meta"] or {}) and a["sources"], "an ordinary question must still be answered from cited knowledge-base content"
        # the investigation helper cannot be used to run a state-changing tool
        with SessionLocal() as db:
            user = db.get(User, uuid.UUID(uid))
            status, out = tools.run_read_only(db, user, "sync_enrollment_access", {"course_code": "FULLSTACK-101"})
            assert status == "denied" and "read-only" in out["reason"]
            status, out = tools.run_read_only(db, user, "run_shell", {"cmd": "dir"})
            assert status == "denied"
            status, _ = tools.run_read_only(db, user, "inspect_lesson_playback", {"lesson_id": "x" * 500})
            assert status == "error"                                                   # validated input
            db.commit()
            audited = {t for t in db.scalars(select(ToolAudit.status).where(ToolAudit.user_id == user.id))}
            assert {"denied", "error"} <= audited
    finally:
        with SessionLocal() as db:
            db.execute(delete(User).where(User.email == em))
            db.commit()
