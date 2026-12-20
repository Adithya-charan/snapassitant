"""Provider / integration status for the audit. Prints ONLY non-secret facts (booleans, HTTP status codes, model names, byte counts).
Secrets are read from .env inside this process and never printed. Run: backend/.venv/Scripts/python.exe backend/scripts/audit_providers.py"""
import re
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402

from app.config import get_settings  # noqa: E402

S = get_settings()
SECRETISH = re.compile(r"[A-Za-z0-9_\-\.]{28,}")


def safe(x: object, n: int = 160) -> str:
    return SECRETISH.sub("[redacted]", str(x))[:n]


def line(area: str, status: str, detail: str = "") -> None:
    print(f"{area:<28} {status:<15} {safe(detail)}", flush=True)


def timed(fn):
    t0 = time.perf_counter()
    try:
        return fn(), int((time.perf_counter() - t0) * 1000), None
    except Exception as e:  # noqa: BLE001
        return None, int((time.perf_counter() - t0) * 1000), e


print(f"{'AREA':<28} {'STATUS':<15} DETAIL (no secrets are ever printed)")
print("-" * 100)

# ---------------- database
def db():
    from sqlalchemy import text

    from app.db.session import SessionLocal
    with SessionLocal() as d:
        ver = d.execute(text("select version_num from alembic_version")).scalar()
        vec = d.execute(text("select count(*) from pg_extension where extname='vector'")).scalar()
        counts = {t: d.execute(text(f"select count(*) from {t}")).scalar() for t in ("users", "knowledge_documents", "knowledge_chunks", "conversations", "telemetry_events")}
        return ver, vec, counts
r, ms, e = timed(db)
line("Neon PostgreSQL", "WORKING" if r else "FAILING", f"{ms} ms; alembic head={r[0] if r else '?'}; pgvector={'yes' if r and r[1] else 'NO'}; rows={r[2] if r else e}")

# ---------------- LLM providers (real health probes; fallback is not used here)
from app.llm import router as llm  # noqa: E402
for p in llm.status_all(force=True):
    st = {"available": "WORKING", "not_configured": "NOT CONFIGURED", "model_missing": "FAILING", "unavailable": "FAILING"}.get(p["status"], p["status"])
    line(f"LLM {p['id']}", st, f"{p['status']}; model={p.get('model')}; {p.get('latency_ms')} ms; {p.get('detail','')}")
line("Default model id", "INFO", f"{llm.default_id('main')} (realtime/LiveKit voice: {S.realtime_llm_provider}/{S.realtime_llm_model})")
line("Fallback allowed", "INFO", f"allow_model_fallback={S.allow_model_fallback} (explicit user selection is tested separately: tests/test_router.py)")

# ---------------- Ollama
root = re.sub(r"/v1/?$", "", S.ollama_base_url)
def tags():
    return httpx.get(f"{root}/api/tags", timeout=10).json()
r, ms, e = timed(tags)
line("Ollama (local)", "WORKING" if r else "FAILING", f"{ms} ms; models={[m['name'] for m in r.get('models', [])] if r else e}")

# ---------------- LiveKit (real server API call with the configured key/secret; creates and deletes one empty test room)
from app.integrations import livekit as lk  # noqa: E402
def lkcheck():
    name = f"audit-{int(time.time())}"
    lk.create_room(name)
    parts = lk.list_participants(name)
    lk.delete_room(name)
    return len(parts)
if S.livekit_url and S.livekit_api_key and S.livekit_api_secret:
    r, ms, e = timed(lkcheck)
    line("LiveKit server API", "WORKING" if r is not None else "FAILING", f"create/list/delete room {ms} ms; participants={r}; url_scheme={S.livekit_url.split(':')[0]}; err={safe(e) if e else '-'}")
else:
    line("LiveKit server API", "NOT CONFIGURED", "LIVEKIT_URL/API_KEY/API_SECRET missing")

# ---------------- Beyond Presence (key + avatar verified against the provider; ids/keys not printed)
if S.bey_api_key:
    h = {"x-api-key": S.bey_api_key}
    r, ms, e = timed(lambda: httpx.get("https://api.bey.dev/v1/auth/verify", headers=h, timeout=20).status_code)
    line("Beyond Presence API key", "WORKING" if r == 204 else "FAILING", f"GET /v1/auth/verify -> {r} (204 = valid) {ms} ms {safe(e) if e else ''}")
    if S.bey_avatar_id:
        r, ms, e = timed(lambda: httpx.get(f"https://api.bey.dev/v1/avatars/{S.bey_avatar_id}", headers=h, timeout=20))
        if r is not None and r.status_code == 200:
            j = r.json()
            line("Beyond Presence avatar id", "WORKING", f"is a real avatar: name={j.get('name')!r} status={j.get('status')} model={j.get('model')} visibility={j.get('visibility')}")
        else:
            line("Beyond Presence avatar id", "FAILING", f"GET /v1/avatars/<id> -> {getattr(r, 'status_code', e)} {safe(getattr(r, 'text', ''), 120)}")
    else:
        line("Beyond Presence avatar id", "NOT CONFIGURED", "BEY_AVATAR_ID empty")
    r, ms, e = timed(lambda: httpx.get("https://api.bey.dev/v1/usage", headers=h, timeout=20))
    line("Beyond Presence usage/plan", "INFO", f"GET /v1/usage -> {getattr(r, 'status_code', e)}; {safe(getattr(r, 'text', ''), 220) if r is not None and r.status_code == 200 else ''}")
else:
    line("Beyond Presence", "NOT CONFIGURED", "BEY_API_KEY empty")

# ---------------- Sarvam: real TTS -> real STT round trip, three languages
from app.integrations import sarvam  # noqa: E402
if S.sarvam_api_key:
    for lang, txt in (("en", "Hello, my course is not opening after payment."), ("hi", "नमस्ते, भुगतान के बाद मेरा कोर्स नहीं खुल रहा है।"), ("te", "నమస్కారం, చెల్లింపు తర్వాత నా కోర్సు తెరుచుకోవడం లేదు.")):
        a, ms1, e1 = timed(lambda: sarvam.synthesize(txt, lang))
        if not a:
            line(f"Sarvam TTS {lang}", "FAILING", safe(e1)); continue
        t, ms2, e2 = timed(lambda: sarvam.transcribe(a, lang, content_type="audio/wav"))
        words = lambda x: set(re.findall(r"\w+", (x or "").lower()))  # noqa: E731
        overlap = len(words(txt) & words(t)) / max(1, len(words(txt))) if t else 0
        line(f"Sarvam TTS->STT {lang}", "WORKING" if t and overlap >= 0.5 else "PARTIAL" if t else "FAILING",
             f"tts {len(a)//1024} KB in {ms1} ms; stt {ms2} ms; word-overlap {overlap:.0%}; heard={safe(t, 90)!r}")
else:
    line("Sarvam", "NOT CONFIGURED", "SARVAM_API_KEY empty")

# ---------------- n8n / Slack / observability
wf = sorted(p.name for p in (ROOT / "n8n" / "workflows").glob("*.json"))
line("n8n instance", "NOT CONFIGURED" if not (S.__dict__.get("n8n_webhook_base") or getattr(S, "n8n_webhook_base", "")) else "CONFIGURED", f"workflow JSON files in repo: {wf}; webhook base set={bool(getattr(S, 'n8n_webhook_base', ''))}; hmac set={bool(getattr(S, 'n8n_hmac_secret', ''))}")
line("Sentry / OTel", "NOT CONFIGURED" if not (S.sentry_dsn or S.otel_exporter_otlp_endpoint) else "CONFIGURED", f"sentry={bool(S.sentry_dsn)} otlp={bool(S.otel_exporter_otlp_endpoint)}")
line("TURN relay", "NOT CONFIGURED" if not S.turn_urls else "CONFIGURED", f"turn_urls set={bool(S.turn_urls)}; stun={S.stun_urls}")
