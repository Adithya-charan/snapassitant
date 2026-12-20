"""Assistant settings: model selection (Gemma always listed), provider health, diagnostics consent."""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.rate_limit import limiter
from app.db.models import User
from app.db.session import get_db
from app.deps import current_user
from app.llm import router as llm

router = APIRouter(prefix="/assistant", tags=["assistant"])


def _settings_out(user: User) -> dict:
    return {"model": user.model_pref, "default_model": llm.default_id("main"), "diagnostics_consent": user.diagnostics_consent}


@router.get("/models")
def models(refresh: bool = False, user: User = Depends(current_user)):
    """Provider list with live health. Never contains API keys."""
    return {"providers": llm.status_all(force=refresh), **_settings_out(user)}


class SettingsIn(BaseModel):
    model: str | None = None
    set_model: bool = False              # distinguishes "leave unchanged" from "back to default" (model=None)
    diagnostics_consent: bool | None = None


@router.put("/settings")
def update_settings(body: SettingsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.set_model:
        if body.model is not None:
            reg = llm.registry()
            if body.model not in reg:
                raise HTTPException(422, "Unknown model")
            if not reg[body.model].configured:
                raise HTTPException(409, "That model is awaiting credentials and cannot be selected yet.")
        user.model_pref = body.model
    if body.diagnostics_consent is not None:
        user.diagnostics_consent = body.diagnostics_consent
    db.commit()
    return _settings_out(user)


@router.post("/models/{provider_id}/test")
@limiter.limit("10/minute")
def test_model(request: Request, provider_id: str, user: User = Depends(current_user)):
    """Real round-trip to one provider, with fallback disabled so the answer is about THAT provider only."""
    if provider_id not in llm.registry():
        raise HTTPException(404, "Unknown model")
    h = llm.health(provider_id, force=True)
    if h.status != "available":
        return {"ok": False, "status": h.status, "detail": h.detail}
    t0 = time.perf_counter()
    try:
        r = llm.complete([{"role": "user", "content": "Reply with the single word OK."}], selection=provider_id, max_tokens=12, timeout=90, allow_fallback=False)
        return {"ok": True, "status": "available", "latency_ms": int((time.perf_counter() - t0) * 1000), "reply": r.text[:40], "model": r.model}
    except llm.LLMError as e:
        return {"ok": False, "status": "unavailable", "detail": str(e)[:160]}
