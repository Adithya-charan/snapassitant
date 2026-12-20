"""Voice: Sarvam STT/TTS, the AI-voice turn (Groq realtime model), and the optional Beyond Presence avatar."""
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1.common import own_conversation
from app.api.v1.conversations import _do_send
from app.avatar import service as avatar_svc
from app.config import get_settings
from app.core.rate_limit import limiter
from app.db.models import User
from app.db.session import get_db
from app.deps import current_user, require_roles
from app.integrations import beyond_presence as bey
from app.integrations import livekit as lkint
from app.integrations import sarvam
from app.schemas.support import SendResult

router = APIRouter(prefix="/voice", tags=["voice"])
MAX_AUDIO = 4 * 1024 * 1024


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=2500)
    language: str = "en"


@router.get("/languages")
def languages(user: User = Depends(current_user)):
    s = get_settings()
    return {"voice_available": bool(s.sarvam_api_key), "languages": [{"code": k, "locale": v} for k, v in sarvam.LANGS.items()],
            "avatar_available": bey.configured() and bool(s.livekit_url)}


def _err(e: sarvam.SarvamError) -> HTTPException:
    return HTTPException(503 if isinstance(e, sarvam.SarvamNotConfigured) else 502, str(e))


@router.post("/transcribe")
@limiter.limit("20/minute")
def transcribe(request: Request, file: UploadFile = File(...), language: str = Form("en"), user: User = Depends(current_user)):
    data = file.file.read(MAX_AUDIO + 1)
    if len(data) > MAX_AUDIO:
        raise HTTPException(413, "Recording too long. Keep it under 30 seconds.")
    if len(data) < 800:
        raise HTTPException(422, "That recording was empty. Hold the mic button and speak.")
    try:
        text = sarvam.transcribe(data, language, content_type=file.content_type or "audio/wav")
    except sarvam.SarvamError as e:
        raise _err(e)
    if not text:
        raise HTTPException(422, "I couldn't hear anything. Please try again.")
    return {"transcript": text, "language": language}


@router.post("/speak")
@limiter.limit("30/minute")
def speak(request: Request, body: SpeakIn, user: User = Depends(current_user)):
    try:
        audio = sarvam.synthesize(body.text, body.language)
    except sarvam.SarvamError as e:
        raise _err(e)
    return Response(content=audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@router.post("/conversations/{conv_id}/turn", response_model=SendResult)
@limiter.limit("20/minute")
def voice_turn(request: Request, conv_id: uuid.UUID, file: UploadFile = File(...), language: str = Form("en"),
               user: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    """AI-voice mode: speech -> Sarvam STT -> same grounded pipeline, answered by the *realtime* LLM (Groq) -> text (client calls /speak)."""
    conv = own_conversation(db, conv_id, user)
    data = file.file.read(MAX_AUDIO + 1)
    if len(data) > MAX_AUDIO or len(data) < 800:
        raise HTTPException(422, "Recording too long or empty.")
    try:
        text = sarvam.transcribe(data, language, content_type=file.content_type or "audio/wav")
    except sarvam.SarvamError as e:
        raise _err(e)
    if not text:
        raise HTTPException(422, "I couldn't hear anything. Please try again.")
    return _do_send(db, conv, user, text, llm_role="realtime", modality="voice")


class AvatarSpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=900)
    language: str = "en"


def _avatar_err(e: Exception) -> HTTPException:
    if isinstance(e, avatar_svc.SessionNotFound):
        return HTTPException(404, "That avatar session has ended.")
    if isinstance(e, sarvam.SarvamError):
        return _err(e)
    return HTTPException(503, str(e))


@router.post("/avatar/session")
@limiter.limit("5/minute")
def avatar_session(request: Request, user: User = Depends(require_roles("student"))):
    """Starts a Beyond Presence avatar in a private LiveKit room and only answers once the avatar is really publishing video.
    Optional: any failure leaves the ordinary AI voice working (the message says so)."""
    try:
        return avatar_svc.start(user.id, user.name)
    except (avatar_svc.AvatarUnavailable, lkint.LiveKitNotConfigured) as e:
        raise HTTPException(503, f"{e} Voice-only mode is available.")


@router.post("/avatar/session/{session_id}/speak")
@limiter.limit("20/minute")
def avatar_speak(request: Request, session_id: str, body: AvatarSpeakIn, user: User = Depends(require_roles("student"))):
    """Sarvam speech -> 16 kHz PCM -> the avatar, which speaks it with lip-sync. The browser hears/sees it through the avatar's own tracks."""
    if body.language not in sarvam.LANGS:
        raise HTTPException(422, "Unsupported language.")
    try:
        return avatar_svc.speak(session_id, user.id, body.text, body.language)
    except (avatar_svc.SessionNotFound, avatar_svc.AvatarUnavailable, sarvam.SarvamError) as e:
        raise _avatar_err(e)


@router.post("/avatar/session/{session_id}/interrupt", status_code=204)
def avatar_interrupt(session_id: str, user: User = Depends(require_roles("student"))):
    try:
        avatar_svc.interrupt(session_id, user.id)
    except (avatar_svc.SessionNotFound, avatar_svc.AvatarUnavailable) as e:
        raise _avatar_err(e)


@router.get("/avatar/session/{session_id}")
def avatar_status(session_id: str, user: User = Depends(require_roles("student"))):
    try:
        return avatar_svc.status(session_id, user.id)
    except avatar_svc.SessionNotFound as e:
        raise _avatar_err(e)


@router.post("/avatar/session/{session_id}/end", status_code=204)
def avatar_end(session_id: str, room: str | None = None, user: User = Depends(require_roles("student"))):
    """Always ends the billed provider session and removes the room, even after a server restart (then `room` names the room to remove)."""
    try:
        known = avatar_svc.end(session_id, user.id, "student_ended")
    except avatar_svc.SessionNotFound as e:
        raise _avatar_err(e)
    if not known and room and room.startswith("resolveiq-avatar-"):
        try:
            lkint.delete_room(room)
        except Exception:  # noqa: BLE001
            pass
