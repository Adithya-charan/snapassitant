"""Fast unit tests: deterministic decision logic that must never depend on an LLM."""
import pytest

from app.memory.lexicon import FAILED, HUMAN, SENSITIVE, SUCCESS, is_frustrated
from app.memory.ledger import mentioned_steps
from app.rag import grounding
from app.rag.chunker import chunk_markdown, split_frontmatter


@pytest.mark.parametrize("text", [
    "I already tried that", "nothing changed", "that didn't help", "still not working", "no luck", "that failed",
    "काम नहीं किया", "kaam nahi kiya", "पहले ही कर लिया", "phir bhi same problem", "పని చేయలేదు", "work avvaledu", "ఇప్పటికే చేశాను"])
def test_failure_phrases_detected(text):
    assert FAILED.search(text), text


@pytest.mark.parametrize("text", ["it worked, thanks", "working now", "ठीक हो गया", "theek ho gaya", "I can access it now", "పని చేస్తోంది"])
def test_success_phrases_detected(text):
    assert SUCCESS.search(text), text


@pytest.mark.parametrize("text", [
    "I want to talk to a human", "connect me to support", "I need a real person", "call me back", "don't want to talk to a bot",
    "agent please", "इंसान से बात करनी है", "mujhe call karo", "agent tho matladali", "మనిషితో మాట్లాడాలి"])
def test_human_requests_detected(text):
    assert HUMAN.search(text), text


@pytest.mark.parametrize("text", ["I want a refund", "this is a scam", "I'll go to consumer court", "delete my account", "my account was hacked"])
def test_sensitive_topics_escalate(text):
    assert SENSITIVE.search(text), text


@pytest.mark.parametrize("text", ["what is your refund policy", "how do I reset my password", "where is my certificate", "I cannot log in"])
def test_normal_questions_are_not_misrouted(text):
    assert not HUMAN.search(text) and not SENSITIVE.search(text) and not FAILED.search(text), text


def test_frustration_signals():
    assert is_frustrated("THIS IS USELESS AND STUPID")
    assert not is_frustrated("how do I download my certificate")


def test_step_mentions_map_to_ids_and_respect_candidates():
    c = {"access-relogin", "access-cache", "access-refresh"}
    assert mentioned_steps("I already logged out and logged in again", c) == ["access-relogin"]
    assert set(mentioned_steps("tried clearing cookies and also logging out", c)) == {"access-relogin", "access-cache"}
    assert mentioned_steps("tried incognito", {"access-cache"}) == ["access-cache"]
    assert mentioned_steps("tried logging out", {"access-cache"}) == []         # not a candidate for this playbook
    assert mentioned_steps("hello", c) == []


CTX = ["Refunds are processed within 7 business days of approval. Contact support to request one.", "Certificates are issued after 100% course completion."]


def test_grounding_accepts_supported_answer():
    assert grounding.check("Refunds take 7 business days after approval [1].", CTX, "how long for refunds").ok


@pytest.mark.parametrize("answer,reason", [
    ("Refunds take 14 business days [1].", "ungrounded_numbers"),                   # invented number
    ("Refunds are instant [3].", "invalid_citation"),                              # citation to a chunk that does not exist
    ("I don't have that information.", "model_abstained"),
    ("", "empty"),
    ("Bananas contain potassium and grow in tropical climates around equator.", "low_overlap"),
])
def test_grounding_rejects_unsupported_answers(answer, reason):
    g = grounding.check(answer, CTX, "refund question")
    assert not g.ok and g.reason.startswith(reason)


def test_grounding_ignores_list_markers():
    assert grounding.check("1. Contact support\n2. Request a refund [1]\n3. Wait for approval", CTX, "refund").ok


def test_chunker_keeps_step_ids_and_headings():
    md = "---\ntitle: T\ncategory: login\n---\n# Login\n\nIntro text here.\n\n## Step 1: Check password {#login-check-creds}\n\nCheck caps lock.\n\n## Step 2: Reset {#login-reset}\n\nUse forgot password."
    parsed = split_frontmatter(md)
    assert parsed.meta["category"] == "login"
    chunks = chunk_markdown(parsed.body, "T")
    ids = [c.step_id for c in chunks if c.step_id]
    assert ids == ["login-check-creds", "login-reset"]
    assert all(c.token_count <= 600 and c.text.strip() for c in chunks)


def test_password_check_reports_busy_not_wrong_password(monkeypatch):
    from argon2.exceptions import VerificationError

    from app.core import security

    real = security._ph
    h = real.hash("right-password-1")

    class Starved:
        def verify(self, *a, **k):
            raise VerificationError("Memory allocation error")

    monkeypatch.setattr(security, "_ph", Starved())
    monkeypatch.setattr(security.time, "sleep", lambda s: None)
    with pytest.raises(security.PasswordCheckBusy):
        security.verify_password("x", h)
    monkeypatch.setattr(security, "_ph", real)
    assert security.verify_password("right-password-1", h) and not security.verify_password("wrong", h)
