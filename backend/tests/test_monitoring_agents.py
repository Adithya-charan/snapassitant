"""Detection, minimisation, tool permissions and independent verification.
Uses throw-away developer fixtures in the real database (cleaned up after every test); no real student is touched."""
import pytest
from sqlalchemy import select

from app.agents import tools
from app.agents.bus import Bus
from app.agents.schemas import ActionResult, Diagnosis, IncidentContext, ProposedAction, Subject, VerifyRequest
from app.agents.specialists import VerificationAgent
from app.db.models import Incident, SimEnrollment, TelemetryEvent, ToolAudit
from app.db.session import SessionLocal
from app.devmode import scenarios as sc
from app.monitoring import incidents as inc_svc
from app.monitoring.ingest import ingest
from app.monitoring.sanitize import clean_path, clean_payload, mask

LESSON = "/learn/FULLSTACK-101/FULLSTACK-101-L2"


# ------------------------------------------------------------------ pure data-minimisation tests
def test_mask_hides_identifiers_and_secrets():
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijk"
    out = mask(f"mail me at jane.doe@example.com or +91 98765 43210, Authorization: Bearer {jwt} password=hunter2")
    for leaked in ("jane.doe", "98765", "eyJhbGci", "hunter2"):
        assert leaked not in out


def test_clean_path_drops_host_query_and_ids():
    assert clean_path("http://localhost:5173/api/v1/platform/lessons/FULLSTACK-101-L2/playback?token=abc#x") == "/platform/lessons/FULLSTACK-101-L2/playback"
    assert clean_path("/api/v1/incidents/b19fc097-7c92-4497-b995-cce7ca9bccbc/approve") == "/incidents/:id/approve"
    assert clean_path("/api/v1/tests/attempts/42") == "/tests/attempts/:n"


def test_clean_payload_drops_unknown_fields_and_coerces_types():
    p = clean_payload("api_request", {"method": "GET", "path": "/x?secret=1", "status": "403", "cookie": "sid=abc", "body": "private text",
                                      "password": "p", "duration_ms": "oops"})
    assert p == {"method": "GET", "path": "/x", "status": 403}
    assert clean_payload("mic_ok", {"anything": "else"}) == {}
    assert clean_payload("not_a_kind", {"a": 1}) == {}


# ------------------------------------------------------------------ detector (real DB)
@pytest.fixture()
def db():
    with SessionLocal() as s:
        yield s
        s.rollback()
        sc.cleanup(s)


def fx(db, tag, **kw):
    """Fixture student, committed (tools run on their own DB session, like in production)."""
    u = sc.make_user(db, tag, **kw)
    db.commit()
    return u


def send(db, user, *events, mode="production"):
    return ingest(db, user, "unit-test", [sc.ev(k, p, page=pg) if not isinstance(k, dict) else k for (k, p, pg) in events], mode=mode)


def incidents(db, user, mode="production"):
    db.expire_all()
    return list(db.scalars(select(Incident).where(Incident.user_id == user.id, Incident.mode == mode)))


def api(path, status, **kw):
    return ("api_request", {"method": "GET", "path": path, "status": status, **kw}, LESSON)


def test_without_consent_nothing_is_stored_and_nothing_detected(db):
    u = fx(db, "noconsent", payment="success", access="not_granted")
    u.diagnostics_consent = False
    r = send(db, u, api("/platform/lessons/:id/playback", 403, code="ACCESS_NOT_GRANTED"))
    assert r["accepted"] == 0 and r["reason"] == "no_consent"
    assert db.scalar(select(TelemetryEvent).where(TelemetryEvent.user_id == u.id)) is None and incidents(db, u) == []


def test_single_server_error_is_not_an_incident_but_repeats_are(db):
    u = fx(db, "api")
    send(db, u, api("/platform/courses", 500))
    assert incidents(db, u) == []                       # one blip: ignored
    send(db, u, api("/platform/courses", 500))
    assert incidents(db, u) == []                       # two: still below the threshold (3)
    send(db, u, api("/platform/courses", 503))
    got = incidents(db, u)
    assert [i.kind for i in got] == ["api_unreliable"] and got[0].mode == "production"


def test_a_success_between_failures_resets_the_count(db):
    u = fx(db, "reset")
    send(db, u, api("/platform/jobs", 500), api("/platform/jobs", 500), api("/platform/jobs", 200), api("/platform/jobs", 500))
    assert incidents(db, u) == []


def test_different_endpoints_failing_once_each_do_not_add_up(db):
    u = fx(db, "mixed")
    send(db, u, api("/a", 500), api("/b", 500), api("/c", 500))
    assert incidents(db, u) == []


def test_repeated_denied_playback_is_one_grouped_incident(db):
    u = fx(db, "dedupe", payment="success", access="not_granted")
    for _ in range(4):
        send(db, u, api("/platform/lessons/:id/playback", 403, code="ACCESS_NOT_GRANTED"))
    got = incidents(db, u)
    assert len(got) == 1 and got[0].kind == "playback_failure" and got[0].occurrences >= 4


def test_short_buffering_is_ignored_long_stall_is_flagged_and_recovery_dismisses_it(db):
    u = fx(db, "stall", payment="success", access="active")
    send(db, u, ("video_state", {"state": "buffering", "lesson": "L2", "wait_ms": 4000}, LESSON))
    assert incidents(db, u) == []
    send(db, u, ("video_state", {"state": "buffering", "lesson": "L2", "wait_ms": 20000}, LESSON))
    assert [i.status for i in incidents(db, u)] == ["detected"]
    send(db, u, ("video_state", {"state": "playing", "lesson": "L2"}, LESSON))
    got = incidents(db, u)
    assert got[0].status == "dismissed" and got[0].notify_student is False      # transient: the student is not bothered


def test_normal_activity_creates_no_incident(db):
    u = fx(db, "normal", payment="success", access="active")
    send(db, u, ("page_view", {"path": "/courses", "feature": "courses"}, "/courses"), api("/platform/courses", 200, duration_ms=80),
         ("page_view", {"path": LESSON, "feature": "lesson"}, LESSON), api("/platform/lessons/:id/playback", 200, duration_ms=60),
         ("video_state", {"state": "playing", "lesson": "L2"}, LESSON), ("mic_ok", {}, "/mock-interview"))
    assert incidents(db, u) == []


def test_production_and_developer_incidents_never_mix(db):
    u = fx(db, "modes", payment="success", access="not_granted")
    send(db, u, api("/platform/lessons/:id/playback", 403, code="ACCESS_NOT_GRANTED"), mode="developer")
    assert incidents(db, u, "production") == [] and len(incidents(db, u, "developer")) == 1
    send(db, u, api("/platform/lessons/:id/playback", 403, code="ACCESS_NOT_GRANTED"))
    assert len(incidents(db, u, "production")) == 1 and len(incidents(db, u, "developer")) == 1


def test_stored_events_contain_only_allowlisted_fields(db):
    u = fx(db, "stored")
    send(db, u, api("/platform/courses?token=abc", 200, cookie="sid=1", body="private"))
    row = db.scalar(select(TelemetryEvent).where(TelemetryEvent.user_id == u.id))
    assert set(row.payload) <= {"method", "path", "status", "duration_ms", "network_error", "timeout", "code"} and "abc" not in str(row.payload)


# ------------------------------------------------------------------ tool permissions
def make_incident(db, u, mode="developer"):
    inc, _ = inc_svc.upsert(db, user_id=u.id, session_id="t", kind="playback_failure", target="lesson:x", mode=mode, page=LESSON, activity=None,
                            severity="warning", evidence={"summary": "t", "kind": "api_request", "at": "2026-01-01T00:00:00+00:00"})
    db.commit()
    return inc


def action(tool, **inputs):
    return ProposedAction(id="a1", tool=tool, label=tool, permission="approval_required", requires_approval=True, reason="t", inputs=inputs)


@pytest.mark.parametrize("tool", sorted(tools.FORBIDDEN))
def test_forbidden_tools_are_refused_even_when_approved_and_are_audited(db, tool):
    u = fx(db, "forbid", payment="success", access="not_granted")
    inc = make_incident(db, u)
    res = tools.execute(db, inc, action(tool), approved=True)
    assert res.status == "denied" and not res.claims_success
    row = db.scalar(select(ToolAudit).where(ToolAudit.incident_id == inc.id, ToolAudit.tool == tool))
    assert row and row.permission == "forbidden" and row.status == "denied"


def test_unknown_tool_is_refused(db):
    u = fx(db, "unknown")
    assert tools.execute(db, make_incident(db, u), action("format_disk"), approved=True).status == "denied"


def test_approval_required_tool_does_nothing_without_approval(db):
    u = fx(db, "needapproval", payment="success", access="not_granted")
    res = tools.execute(db, make_incident(db, u), action("sync_enrollment_access", course_code="FULLSTACK-101"), approved=False)
    assert res.status == "awaiting_approval"
    db.expire_all()
    assert db.scalar(select(SimEnrollment.access_status).where(SimEnrollment.student_ref == u.techsnap_student_ref)) == "not_granted"


def test_sync_access_refuses_when_payment_did_not_succeed(db):
    u = fx(db, "unpaid", payment="pending", access="not_granted")
    res = tools.execute(db, make_incident(db, u), action("sync_enrollment_access", course_code="FULLSTACK-101"), approved=True)
    assert res.status == "denied" and "not 'success'" in res.output["reason"]
    db.expire_all()
    assert db.scalar(select(SimEnrollment.access_status).where(SimEnrollment.student_ref == u.techsnap_student_ref)) == "not_granted"


def test_production_incident_cannot_act_on_a_developer_fixture(db):
    u = fx(db, "mismatch", payment="success", access="not_granted")
    res = tools.execute(db, make_incident(db, u, mode="production"), action("sync_enrollment_access", course_code="FULLSTACK-101"), approved=True)
    assert res.status == "denied" and "mismatch" in res.output["reason"].lower()


def test_approved_sync_really_changes_state_for_a_paid_student(db):
    u = fx(db, "paid", payment="success", access="not_granted")
    res = tools.execute(db, make_incident(db, u), action("sync_enrollment_access", course_code="FULLSTACK-101"), approved=True)
    assert res.status == "ok"
    db.expire_all()
    assert db.scalar(select(SimEnrollment.access_status).where(SimEnrollment.student_ref == u.techsnap_student_ref)) == "active"


# ------------------------------------------------------------------ verification does not trust the tool
def ctx_for(inc, u):
    return IncidentContext(incident_id=str(inc.id), kind=inc.kind, mode=inc.mode, user_id=str(u.id), student_name=u.name, student_ref=u.techsnap_student_ref,
                           page=LESSON, activity=None, subject=Subject(course_code="FULLSTACK-101", lesson_id="FULLSTACK-101-L2"), timeline=[],
                           occurrences=1, prior_attempts=[], failed_steps=[], account=None, consents={"browser": False})


def verify(db, inc, u, result):
    diag = Diagnosis(hypotheses=[], checks=[], confidence="unresolved", scope="unknown", root_cause=None)
    return VerificationAgent().run(Bus(db, inc.id, "verify"), VerifyRequest(context=ctx_for(inc, u), diagnosis=diag, result=result))


def test_verification_rejects_a_tool_that_claims_success_but_changed_nothing(db):
    u = fx(db, "liar", payment="success", access="not_granted")      # the access really is still blocked
    inc = make_incident(db, u)
    claimed = ActionResult(action_id="a1", tool="sync_enrollment_access", status="ok", output={"synced": True}, claims_success=True)
    v = verify(db, inc, u, claimed)
    assert v.verdict == "failed" and any(c.status == "fail" for c in v.checks)


def test_verification_accepts_only_when_state_really_changed(db):
    u = fx(db, "honest", payment="success", access="not_granted")
    inc = make_incident(db, u)
    res = tools.execute(db, inc, action("sync_enrollment_access", course_code="FULLSTACK-101"), approved=True)
    assert verify(db, inc, u, res).verdict == "verified"


def test_verification_fails_when_the_action_never_ran(db):
    u = fx(db, "denied", payment="pending", access="not_granted")
    inc = make_incident(db, u)
    res = tools.execute(db, inc, action("sync_enrollment_access", course_code="FULLSTACK-101"), approved=True)
    assert verify(db, inc, u, res).verdict == "failed"
