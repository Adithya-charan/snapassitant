"""n8n delivery tested against a local mock webhook server. This verifies OUR side (path, payload, HMAC, failure handling).
It does not prove the importable workflows run inside a real n8n instance (none is configured)."""
import hashlib
import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from app.config import Settings
from app.db.session import SessionLocal
from app.integrations import n8n

received: list[dict] = []
STATUS = {"code": 200}


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        received.append({"path": self.path, "body": body, "sig": self.headers.get("X-ResolveIQ-Signature"), "event": self.headers.get("X-ResolveIQ-Event")})
        self.send_response(STATUS["code"]); self.end_headers()

    def log_message(self, *a): pass


@pytest.fixture()
def server():
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    received.clear(); STATUS["code"] = 200
    yield f"http://127.0.0.1:{srv.server_port}/webhook"
    srv.shutdown()


def settings(monkeypatch, base, secret="s3cret"):
    monkeypatch.setattr(n8n, "get_settings", lambda: Settings(n8n_webhook_base=base, n8n_hmac_secret=secret, database_url="postgresql+psycopg://x/x"))


def test_delivers_signed_event(monkeypatch, server):
    settings(monkeypatch, server)
    with SessionLocal() as db:
        status = n8n.notify(db, "escalation.created", {"escalation_id": "e1", "summary": "hello"})
        db.rollback()
    assert status == "sent"
    r = received[0]
    assert r["path"] == "/webhook/escalation-created" and r["event"] == "escalation.created"
    assert r["sig"] == "sha256=" + hmac.new(b"s3cret", r["body"], hashlib.sha256).hexdigest()
    assert json.loads(r["body"]) == {"event": "escalation.created", "data": {"escalation_id": "e1", "summary": "hello"}}


def test_failure_never_raises(monkeypatch, server):
    settings(monkeypatch, server); STATUS["code"] = 500
    with SessionLocal() as db:
        assert n8n.notify(db, "ticket.updated", {"ticket_id": "t"}) == "failed"
        db.rollback()
    settings(monkeypatch, "http://127.0.0.1:9/webhook")      # nothing listening
    with SessionLocal() as db:
        assert n8n.notify(db, "ticket.updated", {"ticket_id": "t"}) == "failed"
        db.rollback()


def test_not_configured_is_recorded_not_faked(monkeypatch):
    settings(monkeypatch, "")
    with SessionLocal() as db:
        assert n8n.notify(db, "callback.requested", {"x": 1}) == "skipped_not_configured"
        db.rollback()


def test_workflow_exports_are_wellformed_and_match_events():
    d = Path(__file__).resolve().parents[2] / "n8n" / "workflows"
    files = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in d.glob("*.json")}
    for ev in ("escalation-created", "escalation-accepted", "callback-requested", "ticket-updated"):
        wf = files[ev]
        hook = next(n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.webhook")
        assert hook["parameters"]["path"] == ev and hook["parameters"]["options"]["rawBody"] is True
    for name, wf in files.items():
        names = {n["name"] for n in wf["nodes"]}
        assert len(names) == len(wf["nodes"]), name
        for src, out in wf["connections"].items():
            assert src in names
            for branch in out["main"]:
                assert all(c["node"] in names for c in branch)
        assert not any(k in json.dumps(wf).lower() for k in ("api_key", "xoxb-", "hooks.slack.com"))   # no baked-in secrets
