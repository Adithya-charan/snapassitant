"""Reproduces the lesson-video problem as it behaved BEFORE the fix, by switching the new investigation stage off (the knowledge-base path is
byte-for-byte what the assistant did before). Throw-away student, removed afterwards. Prints the assistant's real reply."""
import sys
import uuid
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import delete  # noqa: E402

from app.db.models import User  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.orchestrator import investigate  # noqa: E402

Q = "Why is every lesson showing the same demo video? Investigate the current lesson and tell me what is wrong."
CTX = {"feature": "lesson", "path": "/learn/FULLSTACK-101/FULLSTACK-101-L1", "label": "FULLSTACK-101-L1"}   # what the OLD page sent: no facts
investigate.wants_investigation = lambda *a, **k: False      # = the pre-fix pipeline

with TestClient(app) as c:
    email = f"before-{uuid.uuid4().hex[:6]}@example.com"
    r = c.post("/api/v1/auth/register", json={"email": email, "name": "Before Fix", "password": "password123"})
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    try:
        cid = c.post("/api/v1/conversations", headers=h).json()["id"]
        res = c.post(f"/api/v1/conversations/{cid}/messages", json={"content": Q, "page_context": CTX}, headers=h).json()
        a = next(m for m in res["messages"] if m["role"] == "assistant")
        print("DECISION:", res["decision"], "| sources:", [s["title"] for s in a.get("sources") or []])
        print("REPLY:\n" + a["content"])
    finally:
        with SessionLocal() as db:
            db.execute(delete(User).where(User.email == email))
            db.commit()
