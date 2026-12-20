from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.common import staff
from app.db.models import Conversation, Escalation, Issue, KbGap, SupportTicket, TroubleshootingAttempt, User
from app.db.session import get_db

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/overview")
def overview(user: User = Depends(staff), db: Session = Depends(get_db)):
    convs = db.scalar(select(func.count(Conversation.id))) or 0
    escalated = db.scalar(select(func.count(func.distinct(Escalation.conversation_id)))) or 0
    resolved = db.scalar(select(func.count(Issue.id)).where(Issue.status == "resolved")) or 0
    return {"conversations": convs, "escalated_conversations": escalated, "resolved_by_ai": resolved,
            "escalation_rate": round(escalated / convs, 3) if convs else 0,
            "open_tickets": db.scalar(select(func.count(SupportTicket.id)).where(SupportTicket.status.in_(["open", "in_progress", "waiting_student"]))) or 0}


@router.get("/recurring-issues")
def recurring(user: User = Depends(staff), db: Session = Depends(get_db)):
    cats = db.execute(select(Issue.category, func.count(Issue.id)).group_by(Issue.category).order_by(func.count(Issue.id).desc()).limit(10)).all()
    failing = db.execute(select(TroubleshootingAttempt.step_id, func.count(TroubleshootingAttempt.id)).where(TroubleshootingAttempt.outcome == "failed")
                         .group_by(TroubleshootingAttempt.step_id).order_by(func.count(TroubleshootingAttempt.id).desc()).limit(10)).all()
    return {"top_categories": [{"category": c or "unclassified", "count": n} for c, n in cats],
            "most_failed_steps": [{"step_id": s, "failures": n} for s, n in failing]}


@router.get("/kb-gaps")
def kb_gaps(user: User = Depends(staff), db: Session = Depends(get_db)):
    rows = db.execute(select(KbGap.query, KbGap.reason, func.count(KbGap.id)).group_by(KbGap.query, KbGap.reason).order_by(func.count(KbGap.id).desc()).limit(25)).all()
    return [{"query": q, "reason": r, "count": n} for q, r, n in rows]


@router.get("/escalation-reasons")
def reasons(user: User = Depends(staff), db: Session = Depends(get_db)):
    rows = db.execute(select(Escalation.reason, func.count(Escalation.id)).group_by(Escalation.reason).order_by(func.count(Escalation.id).desc())).all()
    return [{"reason": r, "count": n} for r, n in rows]
