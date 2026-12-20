"""Run a scripted dialogue through the real orchestrator (real DB, embeddings, LLM). Usage:
python scripts/chat_cli.py student1@demo.example.com "msg 1" "msg 2" ..."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select  # noqa: E402

from app.db.models import Conversation, User  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.orchestrator.pipeline import handle_turn  # noqa: E402

with SessionLocal() as db:
    user = db.scalar(select(User).where(User.email == sys.argv[1]))
    conv = Conversation(student_id=user.id)
    db.add(conv); db.flush()
    for m in sys.argv[2:]:
        r = handle_turn(db, conv, user, m)
        db.commit()
        print(f"\nSTUDENT: {m}\nAI [{r.decision}{' / ' + r.escalation_reason if r.escalation_reason else ''}]: {r.text}")
        if r.step: print(f"   (suggested step: {r.step['step_id']})")
        if r.meta.get("grounding"): print(f"   (grounding: {r.meta['grounding']})")
    # leave test data out of the real DB
    db.delete(conv); db.commit()
