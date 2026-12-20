"""Black-box security sweep of the RUNNING backend (localhost:8000) with throw-away accounts. No secrets are printed.
Covers: unauthenticated access to every non-public route (from /openapi.json), role isolation (student -> staff/dev routes), token tampering,
cross-student access, validation/500 resistance, CORS, security headers, login rate limiting.   Writes a summary table to stdout."""
import base64
import json
import re
import sys
import time
import uuid
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from sqlalchemy import delete  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db.models import User  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402

S = get_settings()
BASE = "http://localhost:8000"
API = BASE + "/api/v1"
ZERO = "00000000-0000-0000-0000-000000000000"
res: list[tuple[str, str, str]] = []


def rec(area: str, ok: bool | None, detail: str) -> None:
    res.append((area, "PASS" if ok else "INFO" if ok is None else "FAIL", detail))
    print(f"{'PASS' if ok else 'INFO' if ok is None else 'FAIL':<5} {area:<46} {detail}", flush=True)


def fill(path: str) -> str:
    return re.sub(r"\{[^}]+\}", lambda m: ZERO if re.search(r"id|uuid", m.group(0), re.I) else "x", path)


def register(c: httpx.Client, tag: str):
    email = f"sec-{tag}-{uuid.uuid4().hex[:6]}@example.com"
    r = c.post("/auth/register", json={"email": email, "name": "Sec Probe", "password": "password123"})
    assert r.status_code == 201, r.text
    return email, r.json()["access_token"], r.json()["user"]["id"]


def b64(d: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode()).rstrip(b"=").decode()


def main() -> int:
    c = httpx.Client(base_url=API, timeout=60)
    spec = httpx.get(BASE + "/openapi.json", timeout=30).json()
    ops = [(m.upper(), p, o) for p, item in spec["paths"].items() for m, o in item.items() if m in ("get", "post", "put", "patch", "delete")]
    rec("openapi routes discovered", True, f"{len(ops)} operations / {len(spec['paths'])} paths")
    users: list[str] = []
    try:
        # ---- 1. anonymous sweep (no Authorization header)
        public_ok = {"/health", "/auth/register", "/auth/login", "/auth/refresh", "/auth/logout"}
        leaks, unreachable = [], []
        for m, p, o in ops:
            rel = p.replace("/api/v1", "")
            if rel in public_ok or p.startswith("/api/v1/platform") and m == "GET" or rel in ("/docs", "/openapi.json"):
                continue
            r = c.request(m, fill(rel), json={} if m in ("POST", "PUT", "PATCH") else None, headers={})
            if r.status_code < 300:
                leaks.append(f"{m} {rel} -> {r.status_code}")
            elif r.status_code >= 500:
                unreachable.append(f"{m} {rel} -> {r.status_code}")
        rec("anonymous access to protected routes", not leaks, "none returned 2xx" if not leaks else "; ".join(leaks[:8]))
        rec("anonymous requests never cause a 5xx", not unreachable, "ok" if not unreachable else "; ".join(unreachable[:6]))

        # ---- 2. student cannot reach staff / developer / analytics routes
        e1, t1, u1 = register(c, "a"); users.append(u1)
        e2, t2, u2 = register(c, "b"); users.append(u2)
        H1, H2 = {"Authorization": f"Bearer {t1}"}, {"Authorization": f"Bearer {t2}"}
        staff = [(m, p) for m, p, _ in ops if re.match(r"/api/v1/(agent|dev|admin|analytics)", p)]
        bad = []
        for m, p in staff:
            r = c.request(m, fill(p.replace("/api/v1", "")), json={} if m in ("POST", "PUT", "PATCH") else None, headers=H1)
            if r.status_code < 300 or r.status_code >= 500:
                bad.append(f"{m} {p} -> {r.status_code}")
        rec("student token on staff/dev/analytics routes", not bad, f"{len(staff)} routes all refused (403/404/422)" if not bad else "; ".join(bad[:8]))

        # ---- 3. token tampering
        hdr, pay, sig = t1.split(".")
        claims = json.loads(base64.urlsafe_b64decode(pay + "=" * (-len(pay) % 4)))
        forged_admin = f"{hdr}.{b64({**claims, 'role': 'admin'})}.{sig}"
        none_tok = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64(claims)}."
        expired = f"{hdr}.{b64({**claims, 'exp': int(time.time()) - 3600})}.{sig}"
        for name, tok in (("payload edited to role=admin (bad signature)", forged_admin), ("alg=none", none_tok), ("expired", expired), ("garbage", "abc.def.ghi")):
            r = c.get("/auth/me", headers={"Authorization": f"Bearer {tok}"})
            rec(f"token: {name}", r.status_code == 401, f"HTTP {r.status_code}")

        # ---- 4. cross-student isolation
        cid = c.post("/conversations", headers=H1).json()["id"]
        c.post(f"/conversations/{cid}/messages", json={"content": "hello"}, headers=H1)
        for what, r in (("read other student's conversation", c.get(f"/conversations/{cid}", headers=H2)),
                        ("post into other student's conversation", c.post(f"/conversations/{cid}/messages", json={"content": "hi"}, headers=H2)),
                        ("escalate other student's conversation", c.post("/escalations", json={"conversation_id": cid}, headers=H2))):
            rec(f"isolation: {what}", r.status_code in (403, 404), f"HTTP {r.status_code}")

        # ---- 5. validation / robustness (never 500)
        probes = {
            "login SQL-injection-like email": c.post("/auth/login", json={"email": "' OR 1=1 --", "password": "x"}),
            "login wrong JSON types": c.post("/auth/login", json={"email": ["a"], "password": {"x": 1}}),
            "register weak/short password": c.post("/auth/register", json={"email": f"w-{uuid.uuid4().hex[:5]}@example.com", "name": "x", "password": "1"}),
            "message 3000 chars (limit 2000)": c.post(f"/conversations/{cid}/messages", json={"content": "a" * 3000}, headers=H1),
            "message with NUL byte": c.post(f"/conversations/{cid}/messages", json={"content": "he\x00llo"}, headers=H1),
            "message as wrong type": c.post(f"/conversations/{cid}/messages", json={"content": 12345}, headers=H1),
            "invalid uuid in path": c.get("/conversations/not-a-uuid", headers=H1),
            "huge JSON body (2 MB)": c.post("/telemetry/events", content=b'{"events":[' + b'{"kind":"page_view"},' * 100000 + b'{"kind":"page_view"}]}', headers={**H1, "Content-Type": "application/json"}),
        }
        for name, r in probes.items():
            rec(f"robustness: {name}", r.status_code < 500 and r.status_code != 200 or name.startswith("message with NUL") and r.status_code < 500, f"HTTP {r.status_code}")
        x = c.post(f"/conversations/{cid}/messages", json={"content": "<img src=x onerror=alert(1)> <script>alert(2)</script>"}, headers=H1)
        rec("stored XSS payload accepted as inert text (UI escapes; see grep)", x.status_code == 200, f"HTTP {x.status_code}")

        # ---- 6. CORS + security headers
        evil = httpx.options(API + "/auth/login", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"}, timeout=30)
        good = httpx.options(API + "/auth/login", headers={"Origin": S.cors_origins.split(",")[0], "Access-Control-Request-Method": "POST"}, timeout=30)
        rec("CORS: foreign origin is not allowed", "access-control-allow-origin" not in evil.headers, f"HTTP {evil.status_code}, ACAO={evil.headers.get('access-control-allow-origin')}")
        rec("CORS: configured origin is allowed", good.headers.get("access-control-allow-origin") == S.cors_origins.split(",")[0], f"ACAO={good.headers.get('access-control-allow-origin')}")
        h = httpx.get(API + "/health", timeout=30).headers
        missing = [k for k in ("x-content-type-options", "x-frame-options", "strict-transport-security", "content-security-policy", "referrer-policy") if k not in h]
        rec("security headers present on API responses", not missing, "all present" if not missing else "missing: " + ", ".join(missing))
        rec("API docs exposed (/docs)", None, f"HTTP {httpx.get(BASE + '/docs', timeout=30).status_code} (environment={S.environment}; should be disabled in production)")

        # ---- 7. login rate limiting (last: may briefly throttle this IP)
        codes = [c.post("/auth/login", json={"email": f"nobody-{i}@example.com", "password": "wrong-password"}).status_code for i in range(14)]
        rec("login brute-force is rate limited (429)", 429 in codes, f"status sequence: {codes}")
    finally:
        with SessionLocal() as db:
            for u in users:
                db.execute(delete(User).where(User.id == uuid.UUID(u)))
            db.commit()
    fails = [r for r in res if r[1] == "FAIL"]
    print(f"\n{len([r for r in res if r[1] == 'PASS'])} passed, {len(fails)} failed, {len([r for r in res if r[1] == 'INFO'])} informational")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
