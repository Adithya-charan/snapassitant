"""Does the online compiler's sandbox really have 'no network access from your code to this site' (the page claims so)?
Runs a snippet in the real UI that makes a SYNCHRONOUS XHR to the site's own API from inside the worker."""
from playwright.sync_api import sync_playwright
CODE = """const x = new XMLHttpRequest(); x.open('GET', location.origin + '/api/v1/health', false);
try { x.send(); console.log('same-origin XHR from inside the sandbox -> HTTP ' + x.status + ' ' + x.responseText.slice(0, 40)); } catch (e) { console.log('blocked: ' + e.message); }
console.log('has fetch:', typeof fetch, '| has importScripts:', typeof importScripts, '| has document:', typeof document, '| has localStorage:', typeof localStorage);"""
with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge", headless=True)
    p = b.new_page()
    p.goto("http://localhost:5173/compiler")
    p.locator("textarea").first.fill(CODE)
    p.get_by_role("button", name="Run").first.click()
    p.wait_for_function("() => /XHR|blocked|Error|Stopped/.test(document.body.innerText)", timeout=15000)
    txt = p.evaluate("document.body.innerText")
    print("\n".join(l for l in txt.splitlines() if any(k in l for k in ("XHR", "blocked", "has fetch", "Error", "Stopped"))))
    b.close()
