"""Measured performance of the running system (live servers, throw-away student, MODEST concurrency). Prints no secrets.
Page loads: headless Edge against the production build (vite preview). API/AI/RAG/DB/escalation/messaging: real calls to the real backend, Neon, Ollama and Groq.
Run when nothing else is using the machine: backend/.venv/Scripts/python.exe backend/scripts/audit_perf.py"""
import statistics
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, text  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db.models import SupportTicket, User  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402

API, BASE = "http://localhost:8000/api/v1", "http://localhost:5173"
S = get_settings()
PW = "password123"


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))]


def stat(label: str, xs: list[float]) -> None:
    if not xs:
        print(f"{label:<52} no data")
        return
    print(f"{label:<52} n={len(xs):<3} p50={int(statistics.median(xs)):>6} ms   p95={int(pct(xs, .95)):>6} ms   max={int(max(xs)):>6} ms", flush=True)


def ms(fn):
    t = time.perf_counter()
    r = fn()
    return (time.perf_counter() - t) * 1000, r


def section(title: str) -> None:
    print(f"\n=== {title} ===", flush=True)


def safe(title: str, fn) -> None:
    section(title)
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - a failed measurement must not hide the others
        print(f"ERROR while measuring: {type(e).__name__}: {str(e)[:160]}")


def burst(n: int, fn):
    """n simultaneous calls; returns (wall_ms, [(ms, result)])."""
    gate, out = threading.Barrier(n), [None] * n

    def run(i):
        gate.wait()
        out[i] = ms(fn)
    ts = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    t0 = time.perf_counter()
    [t.start() for t in ts]
    [t.join() for t in ts]
    return (time.perf_counter() - t0) * 1000, out


def main() -> int:
    uids: list[uuid.UUID] = []
    c = httpx.Client(timeout=240)
    email = f"perf-{uuid.uuid4().hex[:6]}@example.com"
    r = c.post(f"{API}/auth/register", json={"email": email, "name": "Perf Audit", "password": PW})
    r.raise_for_status()
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    uids.append(uuid.UUID(r.json()["user"]["id"]))
    try:
        def db_rtt():
            xs = []
            with SessionLocal() as db:
                db.execute(text("select 1"))
                for _ in range(10):
                    xs.append(ms(lambda: db.execute(text("select 1")).scalar())[0])
            stat("Neon round trip (SELECT 1, warm connection)", xs)
        safe("1. Database", db_rtt)

        def api_lat():
            for label, fn in (("GET /health (includes a DB check)", lambda: c.get(f"{API}/health")),
                              ("GET /platform/courses (catalogue, no DB)", lambda: c.get(f"{API}/platform/courses")),
                              ("GET /assistant/models (auth)", lambda: c.get(f"{API}/assistant/models", headers=h)),
                              ("GET /conversations (auth, DB)", lambda: c.get(f"{API}/conversations", headers=h))):
                stat(label, [ms(fn)[0] for _ in range(10)])
            stat("POST /auth/login (argon2 + DB)", [ms(lambda: c.post(f"{API}/auth/login", json={"email": email, "password": PW}))[0] for _ in range(5)])
        safe("2. API latency (sequential)", api_lat)

        def rag():
            from app.rag.embeddings import embed_query
            from app.rag.retriever import retrieve
            qs = ["How do I reset my password?", "I paid but cannot access my course", "certificate not downloading", "how do I join a mock interview", "video buffering"]
            stat("embed_query (Ollama embedding model)", [ms(lambda q=q: embed_query(q))[0] for q in qs])
            with SessionLocal() as db:
                stat("retrieve() = embed + pgvector search (top 5)", [ms(lambda q=q: retrieve(db, q))[0] for q in qs])
        safe("3. RAG retrieval", rag)

        def ai():
            qs = ["How do I update my profile photo?", "How can I download my certificate?", "How do I change my email address?"]
            for model, label in (("gemma-local", "Gemma local (gemma3:1b via Ollama)"), ("groq", "Groq (cloud)")):
                c.put(f"{API}/assistant/settings", json={"set_model": True, "model": model}, headers=h)
                xs = []
                for q in qs:
                    cid = c.post(f"{API}/conversations", headers=h).json()["id"]
                    t, res = ms(lambda: c.post(f"{API}/conversations/{cid}/messages", json={"content": q}, headers=h))
                    used = (next((m for m in reversed(res.json()["messages"]) if m["role"] == "assistant"), {}).get("meta") or {}).get("llm") or {}
                    xs.append(t if used.get("provider") == model else -1)
                good = [x for x in xs if x > 0]
                stat(f"grounded answer end-to-end, {label}", good)
                if len(good) < len(xs):
                    print(f"   ({len(xs) - len(good)} of {len(xs)} answers were not produced by this model; excluded)")
            c.put(f"{API}/assistant/settings", json={"set_model": True, "model": None}, headers=h)
        safe("4. AI answer latency (whole pipeline: validate, retrieve, answer, grounding check, save)", ai)

        def escal():
            a1 = httpx.post(f"{API}/auth/login", json={"email": "agent1@demo.example.com", "password": S.seed_agent_password}, timeout=60).json()["access_token"]
            ah = {"Authorization": f"Bearer {a1}"}
            cid = c.post(f"{API}/conversations", headers=h).json()["id"]
            c.post(f"{API}/conversations/{cid}/messages", json={"content": "My lesson video isn't playing"}, headers=h)
            t, e = ms(lambda: c.post(f"{API}/escalations", json={"conversation_id": cid}, headers=h))
            print(f"{'student: request a human (summary + ticket + notify)':<52} {int(t):>6} ms")
            eid = e.json()["id"]
            t, _ = ms(lambda: httpx.get(f"{API}/agent/queue", headers=ah, timeout=60))
            print(f"{'agent: load the queue':<52} {int(t):>6} ms")
            t, _ = ms(lambda: httpx.post(f"{API}/agent/escalations/{eid}/accept", headers=ah, timeout=60))
            print(f"{'agent: accept (atomic claim + same conversation)':<52} {int(t):>6} ms")
            t, _ = ms(lambda: httpx.get(f"{API}/agent/escalations/{eid}/context", headers=ah, timeout=60))
            print(f"{'agent: open full context (messages + summary)':<52} {int(t):>6} ms")
            stat("agent message -> stored and fanned out (POST)", [ms(lambda i=i: httpx.post(f"{API}/agent/escalations/{eid}/messages", headers=ah, json={"content": f"msg {i}"}, timeout=60))[0] for i in range(5)])
            stat("student reads the conversation (GET)", [ms(lambda: c.get(f"{API}/conversations/{cid}", headers=h))[0] for _ in range(5)])
            httpx.post(f"{API}/agent/escalations/{eid}/resolve", headers=ah, json={"note": "performance probe, closing"}, timeout=60)
        safe("5. Escalation and human messaging (REST)", escal)

        def conc():
            for n, label, fn in ((10, "10 simultaneous GET /health", lambda: c.get(f"{API}/health")),
                                 (6, "6 simultaneous GET /platform/courses", lambda: c.get(f"{API}/platform/courses")),
                                 (4, "4 simultaneous POST /auth/login (argon2, memory-hungry)", lambda: c.post(f"{API}/auth/login", json={"email": email, "password": PW}))):
                wall, out = burst(n, fn)
                codes = sorted({o[1].status_code for o in out})
                print(f"{label:<52} wall={int(wall):>6} ms  slowest={int(max(o[0] for o in out)):>6} ms  status codes={codes}", flush=True)
            c.put(f"{API}/assistant/settings", json={"set_model": True, "model": "gemma-local"}, headers=h)
            cids = [c.post(f"{API}/conversations", headers=h).json()["id"] for _ in range(3)]
            it = iter(cids)
            lock = threading.Lock()

            def one():
                with lock:
                    cid = next(it)
                return c.post(f"{API}/conversations/{cid}/messages", json={"content": "How do I update my profile photo?"}, headers=h)
            wall, out = burst(3, one)
            print(f"{'3 simultaneous assistant answers (one local Gemma)':<52} wall={int(wall):>6} ms  per-request={[int(o[0]) for o in out]}  codes={sorted({o[1].status_code for o in out})}", flush=True)
            c.put(f"{API}/assistant/settings", json={"set_model": True, "model": None}, headers=h)
        safe("6. Modest concurrency", conc)

        def pages():
            from playwright.sync_api import sync_playwright
            pubs = [("/", "Home"), ("/courses", "Courses"), ("/courses/FULLSTACK-101", "Course detail"), ("/compiler", "Online compiler"), ("/login", "Login")]
            auth = [("/dashboard", "Dashboard"), ("/learn/FULLSTACK-101/FULLSTACK-101-L1", "Lesson player"), ("/student", "Assistant page")]
            with sync_playwright() as pw:
                b = pw.chromium.launch(channel="msedge", headless=True)

                def measure(p, url):
                    p.goto(BASE + url, wait_until="load")
                    t = p.evaluate("""() => { const n = performance.getEntriesByType('navigation')[0];
                        return {dcl: n.domContentLoadedEventEnd, load: n.loadEventEnd, kb: Math.round(performance.getEntriesByType('resource').reduce((a, r) => a + (r.transferSize || 0), 0) / 1024) }; }""")
                    t["lcp"] = p.evaluate("""() => new Promise(res => { let v = 0; try { new PerformanceObserver(l => { for (const e of l.getEntries()) v = e.startTime; })
                        .observe({type: 'largest-contentful-paint', buffered: true}); } catch (e) {} setTimeout(() => res(v), 1200); })""")
                    return t

                def run(items, ctx_setup=None):
                    for url, name in items:
                        ctx = b.new_context()
                        p = ctx.new_page()
                        if ctx_setup:
                            ctx_setup(p)
                        runs = [measure(p, url) for _ in range(3)]
                        cold, warm = runs[0], runs[1:]
                        print(f"{name:<16} cold: DCL {int(cold['dcl']):>5} ms  load {int(cold['load']):>5} ms  LCP {int(cold['lcp']):>5} ms  transferred {cold['kb']:>5} KB | "
                              f"warm median: load {int(statistics.median(w['load'] for w in warm)):>5} ms  LCP {int(statistics.median(w['lcp'] for w in warm)):>5} ms", flush=True)
                        ctx.close()

                def login(p):
                    p.goto(f"{BASE}/login")
                    p.fill('input[type="email"]', email)
                    p.fill('input[type="password"]', PW)
                    p.click('button[type="submit"]')
                    p.wait_for_url("**/dashboard**", timeout=30000)
                run(pubs)
                run(auth, login)
                b.close()
        safe("7. Page loads in a real browser (production build; DCL = DOMContentLoaded, LCP = largest contentful paint)", pages)
    finally:
        with SessionLocal() as db:
            db.execute(delete(SupportTicket).where(SupportTicket.student_id.in_(uids)))
            db.execute(delete(User).where(User.id.in_(uids)))
            db.commit()
        c.close()
    print("\n(Speech-to-text / text-to-speech latency, measured separately against the real Sarvam API: see providers.txt. "
          "Human-call connection time: see e2e-webrtc-output.txt.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
