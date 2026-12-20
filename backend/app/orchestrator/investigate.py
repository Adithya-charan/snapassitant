"""Evidence-based investigation of what the student is looking at: a *different* path from knowledge-base Q&A.

Ordinary support questions keep going through retrieval + grounding (so nothing is invented from thin air). A request such as
"investigate the current lesson / why is every lesson showing the same demo video" is not a question the help articles can
answer; it asks the assistant to look at real application state. So:

* it only triggers on explicit investigation language (or the "same demo clip" complaint) about lessons/video,
* it gathers evidence with an allowlisted READ-ONLY tool (audited in tool_audit),
* every statement is labelled VERIFIED (the server checked it just now) or REPORTED (sent by the student's browser, not verified),
* the reply is composed deterministically from that evidence - no LLM writes the diagnosis, so nothing can be invented,
* it never changes anything and says plainly when the fix needs a developer (the assistant cannot edit source code)."""
from __future__ import annotations

import inspect
import re

from sqlalchemy.orm import Session

from app.agents import tools
from app.db.models import User

INVESTIGATE_RX = re.compile(r"\b(investigat\w*|diagnos\w*|look into|find out|what(?:'s| is| are)\s+wrong|check (?:this|the|my|current)\b|figure out|debug|inspect)\b", re.I)
TOPIC_RX = re.compile(r"\b(lessons?|videos?|clips?|playback|player|demo|stream\w*|footage|recording)\b", re.I)
SAME_CLIP_RX = re.compile(r"(?:\b(?:same|identical|duplicate\w*)\b.{0,40}\b(?:videos?|clips?|lessons?|demo)\b|\b(?:videos?|clips?|lessons?|demo)\b.{0,40}\b(?:same|identical)\b|"
                          r"\b(?:demo|sample) (?:videos?|clips?)\b)", re.I)


def wants_investigation(text: str, page_context: dict | None) -> bool:
    ctx = page_context or {}
    on_lesson = ctx.get("feature") == "lesson" or bool((ctx.get("facts") or {}).get("lesson"))
    if not TOPIC_RX.search(text):
        return False
    if SAME_CLIP_RX.search(text):
        return True
    return on_lesson and bool(INVESTIGATE_RX.search(text))


def _mb(n: int) -> str:
    return f"{n / 1_048_576:.1f} MB" if n >= 1_048_576 else f"{max(1, n // 1024)} KB"


def _src(fn) -> str:
    try:
        path = inspect.getsourcefile(fn) or ""
        line = inspect.getsourcelines(fn)[1]
        rel = re.sub(r"^.*?(backend[\\/])", r"backend/", path.replace("\\", "/")) if "backend" in path.replace("\\", "/") else path
        return f"{rel}:{line}"
    except (OSError, TypeError):
        return fn.__qualname__


def compose(ev: dict) -> tuple[str, dict]:
    """Returns (reply text, structured summary stored on the message). Pure function of the evidence."""
    from app.api.v1 import platform as plat
    from app.platform import media

    les, acc, med, cl, tel = ev.get("lesson"), ev.get("access"), ev.get("media") or {}, ev.get("client") or {}, ev.get("telemetry") or {}
    verified: list[str] = []
    reported: list[str] = []
    problems: list[str] = []

    if les:
        verified.append(f"Lesson record: **{les['title']}** ({les['id']}, course {les['course_code']}, {les['lessons_in_course']} lessons).")
        if acc and acc["allowed"]:
            verified.append(f"Your account is allowed to play it ({acc['code'].lower().replace('_', ' ')}).")
        elif acc:
            problems.append(f"The server refuses playback for your account: {acc['code']} — {acc['message']}")
            verified.append(f"Access check: **denied** ({acc['code']}).")
    else:
        verified.append("I could not tell which lesson you are on, so I only checked the catalogue as a whole.")
    if med.get("lessons_checked"):
        if med["same_for_all"]:
            verified.append(f"Video files: **all {med['lessons_checked']} lessons in {med['courses']} courses stream the same file** "
                            f"({_mb(med['size_bytes'])}, fingerprint {str(med['sha256'])[:12]}…). The playback endpoint marks it as a demo video.")
        else:
            verified.append(f"Video files: lessons stream {med['distinct_files']} different files; this lesson's is {_mb(med['size_bytes'])}.")
        if not med.get("exists"):
            problems.append("The video file for this lesson is missing on the server.")
    if ev.get("route") and not ev["route"]["matches"]:
        problems.append(f"Your page reports lesson “{ev['route']['reported_lesson']}”, which differs from the lesson I checked — the page and server disagree.")

    if cl:
        bits = []
        if cl.get("playback_state"):
            bits.append(f"player state **{cl['playback_state']}**")
        if cl.get("ready_state") is not None:
            bits.append(f"ready state {cl['ready_state']}/4")
        if cl.get("error_code"):
            bits.append(f"media error code {cl['error_code']}")
        if cl.get("api_status"):
            bits.append(f"playback request returned HTTP {cl['api_status']}" + (f" ({cl['api_code']})" if cl.get("api_code") else ""))
        if cl.get("position_s") is not None and cl.get("duration_s"):
            bits.append(f"position {cl['position_s']}s of {cl['duration_s']}s")
        if bits:
            reported.append("Player: " + ", ".join(bits) + ".")
        if cl.get("stream_path"):
            reported.append(f"Video source: {cl['stream_path']} (signed access token hidden).")
        if cl.get("demo_video") is not None:
            reported.append(f"The page shows the “demo video” label: {'yes' if cl['demo_video'] else 'no'}.")
        if cl.get("playback_state") == "error" or cl.get("error_code"):
            problems.append("Your browser reports it could not play the video file.")
    else:
        reported.append("No player information was sent from your page, so I can't say what your player is doing.")

    if tel.get("consented"):
        verified.append(f"Your recent monitoring events (last 15 min, only because you allowed monitoring): {tel['events_15m']} related to this lesson, "
                        f"{tel['video_errors']} video errors, {tel['api_errors']} failed requests.")
        if tel["video_errors"] or tel["api_errors"]:
            problems.append("Your own monitoring events show video or request errors for this lesson in the last 15 minutes.")
    else:
        reported.append("Monitoring is off, so I can't see your recent browser events (you can turn it on in your dashboard).")

    # --- conclusion, strictly from the evidence
    if not problems and med.get("same_for_all") and (not les or (acc and acc["allowed"])):
        conclusion = ("**What's wrong:** nothing is broken on your side. The demo catalogue contains only one sample video, and the server sends that same file for "
                      "every lesson, so each lesson shows the same clip. It is a limitation of this demo's content, not a playback fault, and not something a "
                      "support action can repair.")
    elif problems:
        conclusion = "**What I found:** " + " ".join(problems)
        if acc and not acc["allowed"]:
            conclusion += (" That is an account/enrolment state problem, not a video problem. Tell me “my lesson video isn't playing” and I'll take you through the "
                           "access steps one by one, or press **Talk to a human**.")
        elif not med.get("exists"):
            conclusion += " That is a server/content problem I can't fix; a human on the team needs to restore the file."
        else:
            conclusion += " I can't tell more from here. Try **Try again**, reload, or another browser; if it persists a human can look deeper."
    else:
        conclusion = "**What I found:** the server side checks out, but I don't have enough evidence about your player to explain a problem. Tell me what you see."

    can_fix = bool(med.get("same_for_all") and not problems)
    dev = ""
    if can_fix:
        dev = ("\n\n**Details for the developer** (the support assistant cannot edit source code or upload course videos, so I haven't changed anything and "
               "won't claim to have fixed this):\n"
               f"- {_src(media.asset_for)} — `asset_for()` returns the single demo clip for every lesson id; `is_demo()` is therefore always true.\n"
               f"- {_src(plat.playback)} / {_src(plat.stream)} — authorise and stream whatever `asset_for()` returns.\n"
               "- backend/app/platform/catalog.py — lesson entries have no video field. Fix: add per-lesson video assets and a lesson-to-file mapping in `asset_for()`; "
               "`demo_video` then becomes false automatically for lessons that have their own file.")
    sections = ["**Verified by the server just now**\n" + "\n".join(f"- {v}" for v in verified),
                "**Reported by your browser (not independently verified)**\n" + "\n".join(f"- {r}" for r in reported),
                conclusion + dev]
    summary = {"kind": "lesson_investigation", "verified_count": len(verified), "reported_count": len(reported), "problems": problems,
               "same_file_for_all_lessons": bool(med.get("same_for_all")), "lesson": (les or {}).get("id"), "access": (acc or {}).get("code"),
               "file_fingerprint": str(med.get("sha256"))[:12] if med.get("sha256") else None, "changed_anything": False}
    return "\n\n".join(sections), summary


def investigate(db: Session, user: User, text: str, page_context: dict | None):
    """Returns (reply text, meta) or None when this is not an investigation request."""
    if not wants_investigation(text, page_context):
        return None
    facts = (page_context or {}).get("facts") or {}
    lesson_id = facts.get("lesson")
    status, out = tools.run_read_only(db, user, "inspect_lesson_playback", {"lesson_id": lesson_id, "facts": facts})
    if status != "ok":
        return ("I tried to check the lesson on the server but the check itself failed, so I can't tell you what is wrong yet. "
                "I haven't changed anything. Please try again, or press **Talk to a human** and they'll see this conversation."), \
               {"investigation": {"kind": "lesson_investigation", "status": status, "changed_anything": False}}
    reply, summary = compose(out)
    return reply, {"investigation": summary}
