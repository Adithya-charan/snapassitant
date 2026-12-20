from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import get_db

router = APIRouter(tags=["health"])


@router.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("select 1"))
    ext = db.execute(text("select extname from pg_extension where extname='vector'")).scalar()
    return {"status": "ok", "database": "ok", "pgvector": bool(ext)}


@router.get("/health/integrations")
def integrations():
    """Honest status: 'not_configured' means no credentials; nothing here is 'tested' in Phase 1."""
    s = get_settings()

    def st(*vals: str) -> str:
        return "configured_untested" if all(vals) else "not_configured"

    return {
        "llm_main": st(s.llm_model, s.groq_api_key if s.llm_provider == "groq" else "x"),
        "llm_realtime": st(s.realtime_llm_model, s.groq_api_key if s.realtime_llm_provider == "groq" else "x"),
        "livekit": st(s.livekit_url, s.livekit_api_key, s.livekit_api_secret),
        "sarvam": st(s.sarvam_api_key),
        "beyond_presence": st(s.bey_api_key, s.bey_avatar_id),
        "n8n": st(s.n8n_webhook_base),
    }
