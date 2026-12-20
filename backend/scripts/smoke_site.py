"""Smoke test of every website route in a real browser at desktop and phone width, signed out and signed in.
Checks: no uncaught JS error, no horizontal overflow, page has content, no 'undefined'/'NaN'/'[object Object]' leaking into the UI,
every button has a name, no dead '#' links.  Credentials come from .env and are never printed."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from playwright.sync_api import sync_playwright  # noqa: E402

from app.config import get_settings  # noqa: E402

S = get_settings()
BASE = "http://localhost:5173"
PUBLIC = ["/", "/courses", "/courses/FULLSTACK-101", "/roadmaps", "/compiler", "/mock-interview", "/interview-prep", "/mock-tests", "/resume",
          "/snappie", "/events", "/jobs", "/community", "/login", "/login?register=1", "/does-not-exist"]
SIGNED_IN = ["/dashboard", "/courses/FULLSTACK-101", "/mock-tests", "/mock-interview", "/interview-prep", "/resume", "/snappie", "/community",
             "/events", "/jobs", "/learn/FULLSTACK-101/FULLSTACK-101-L1"]
SIZES = {"desktop": (1280, 800), "phone": (390, 844)}
EXPECTED_NOISE = ("Failed to load resource",)    # 401/403 on purpose (signed out / locked lesson) show up as console errors
bad: list[str] = []
checked = 0

JS = """() => {
  const t = document.body.innerText;
  const names = [...document.querySelectorAll('button')].filter(b => b.offsetParent && !(b.innerText || b.getAttribute('aria-label') || b.title || '').trim()).length;
  return { overflow: document.documentElement.scrollWidth - window.innerWidth, len: (document.querySelector('main')||document.body).innerText.trim().length,
           leak: /undefined|NaN|\\[object Object\\]/.test(t), unnamed: names, dead: document.querySelectorAll('a[href="#"]').length };
}"""


def visit(page, path: str, tag: str, errors: list[str]) -> None:
    global checked
    errors.clear()
    page.goto(BASE + path, wait_until="domcontentloaded")
    page.wait_for_timeout(1500)
    for _ in range(14):                      # slow database round trips: give the page up to ~8 s to finish loading
        r = page.evaluate(JS)
        if r["len"] >= 60:
            break
        page.wait_for_timeout(500)
    checked += 1
    problems = []
    if r["overflow"] > 2: problems.append(f"horizontal overflow {r['overflow']}px")
    if r["len"] < 60: problems.append("page is empty")
    if r["leak"]: problems.append("undefined/NaN/[object Object] shown")
    if r["unnamed"]: problems.append(f"{r['unnamed']} button(s) without a name")
    if r["dead"]: problems.append(f"{r['dead']} dead '#' link(s)")
    real = [e for e in errors if not e.startswith(EXPECTED_NOISE)]
    if real: problems.append("JS errors: " + " | ".join(real[:2]))
    if problems:
        bad.append(f"{tag} {path}: " + "; ".join(problems))
    print(("FAIL " if problems else "ok   ") + f"{tag:14} {path}" + (("  -> " + "; ".join(problems)) if problems else ""), flush=True)


def main() -> int:
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="msedge", headless=True)
        for name, (w, h) in SIZES.items():
            ctx = b.new_context(viewport={"width": w, "height": h})
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)[:160]))
            page.on("console", lambda m: errors.append(m.text[:160]) if m.type == "error" else None)
            for p in PUBLIC:
                visit(page, p, f"{name}/out", errors)
            page.goto(BASE + "/login")
            page.fill('input[type="email"]', "student2@demo.example.com")
            page.fill('input[type="password"]', S.seed_student_password)
            page.click('button[type="submit"]')
            page.wait_for_url("**/dashboard", timeout=20000)
            for p in SIGNED_IN:
                visit(page, p, f"{name}/student2", errors)
            ctx.close()
        b.close()
    print(f"\n{checked} page visits, {len(bad)} with problems")
    for x in bad:
        print(" -", x)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
