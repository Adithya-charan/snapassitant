"""Sarvam AI speech: STT (saaras/saarika) and TTS (bulbul). Verified against the live API for en-IN, hi-IN, te-IN."""
from __future__ import annotations

import base64

import httpx

from app.config import get_settings

BASE = "https://api.sarvam.ai"
LANGS = {"en": "en-IN", "hi": "hi-IN", "te": "te-IN"}
MAX_TTS_CHARS = 2500


class SarvamError(RuntimeError):
    """Raised with a message that is safe to show to end users (never contains keys)."""


class SarvamNotConfigured(SarvamError):
    pass


def _headers() -> dict:
    key = get_settings().sarvam_api_key
    if not key:
        raise SarvamNotConfigured("Voice is not configured on this server.")
    return {"api-subscription-key": key}


def _code(lang: str) -> str:
    if lang not in LANGS:
        raise SarvamError("Unsupported language. Use English, Hindi or Telugu.")
    return LANGS[lang]


def transcribe(audio: bytes, lang: str, *, filename: str = "audio.wav", content_type: str = "audio/wav") -> str:
    s = get_settings()
    data = {"model": s.sarvam_stt_model, "language_code": _code(lang)}
    if s.sarvam_stt_model.startswith("saaras"):
        data["mode"] = "transcribe"
    try:
        r = httpx.post(f"{BASE}/speech-to-text", headers=_headers(), files={"file": (filename, audio, content_type)}, data=data, timeout=60)
    except httpx.HTTPError as e:
        raise SarvamError("Speech service is unreachable. Please type your message instead.") from e
    if r.status_code == 429:
        raise SarvamError("Speech service is busy. Try again in a moment.")
    if r.status_code in (401, 403):
        raise SarvamError("Speech service rejected the server credentials.")
    if r.status_code >= 400:
        raise SarvamError("Couldn't understand that audio. Try again, or type your message.")
    return (r.json().get("transcript") or "").strip()


def synthesize(text: str, lang: str, *, sample_rate: int | None = None) -> bytes:
    """WAV bytes. `sample_rate` (e.g. 16000 for the avatar) is requested from Sarvam; if it is refused we retry with the default rate and
    the caller resamples (the real rate is always read from the WAV header)."""
    s = get_settings()
    text = text.strip()
    if not text:
        raise SarvamError("Nothing to speak.")
    text = text[:MAX_TTS_CHARS]
    body = {"text": text, "target_language_code": _code(lang), "model": s.sarvam_tts_model, "speaker": s.sarvam_tts_speaker}
    try:
        r = None
        if sample_rate:
            r = httpx.post(f"{BASE}/text-to-speech", headers={**_headers(), "Content-Type": "application/json"},
                           json={**body, "speech_sample_rate": sample_rate}, timeout=60)
        if r is None or r.status_code >= 400:
            r = httpx.post(f"{BASE}/text-to-speech", headers={**_headers(), "Content-Type": "application/json"}, json=body, timeout=60)
    except httpx.HTTPError as e:
        raise SarvamError("Speech service is unreachable.") from e
    if r.status_code >= 400:
        raise SarvamError("Couldn't generate speech right now.")
    audios = r.json().get("audios") or []
    if not audios:
        raise SarvamError("Speech service returned no audio.")
    return base64.b64decode(audios[0])
