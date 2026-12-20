"""Demo website API (SIMULATED Techsnap platform): catalogue, enrolment, lesson playback, dashboard, community."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.rate_limit import limiter
from app.db.models import (CommunityPost, PostLike, ResumeJob, SimEnrollment, SimPayment, TestAttempt, User, UserItem)
from app.db.session import get_db
from app.deps import current_user
from app.platform import catalog as cat
from app.platform import media
from app.platform.access import course_access, ensure_student_ref

router = APIRouter(prefix="/platform", tags=["platform (demo)"])


def _course_card(c: dict) -> dict:
    return {k: v for k, v in c.items() if k != "modules"}


# ------------------------------------------------------------------ catalogue
@router.get("/meta")
def meta():
    return {"notice": cat.DEMO_NOTICE, "simulated": True}


@router.get("/courses")
def courses(q: str | None = None, level: str | None = None, tag: str | None = None, free: bool | None = None):
    out = cat.COURSES
    if q:
        ql = q.lower()
        out = [c for c in out if ql in c["title"].lower() or ql in c["tagline"].lower() or any(ql in t for t in c["tags"])]
    if level:
        out = [c for c in out if c["level"].lower() == level.lower()]
    if tag:
        out = [c for c in out if tag.lower() in c["tags"]]
    if free is not None:
        out = [c for c in out if (c["price_inr"] == 0) == free]
    return {"items": [_course_card(c) for c in out], "notice": cat.DEMO_NOTICE}


@router.get("/courses/{code}")
def course(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = cat.COURSE_BY_CODE.get(code)
    if not c:
        raise HTTPException(404, "Course not found")
    acc = course_access(db, user, code)
    done = {r.ref for r in db.scalars(select(UserItem).where(UserItem.user_id == user.id, UserItem.kind == "lesson_done"))}
    return {**c, "enrolled": acc.code != "NOT_ENROLLED", "access": {"allowed": acc.allowed, "code": acc.code}, "lessons_done": sorted(done)}


@router.get("/courses/{code}/preview")
def course_public(code: str):
    c = cat.COURSE_BY_CODE.get(code)
    if not c:
        raise HTTPException(404, "Course not found")
    return {**c, "enrolled": False, "access": {"allowed": False, "code": "ANONYMOUS"}, "lessons_done": []}


@router.post("/courses/{code}/enroll", status_code=201)
@limiter.limit("20/minute")
def enroll(request: Request, code: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Demo checkout: records a SIMULATED payment and grants access. No real money moves."""
    c = cat.COURSE_BY_CODE.get(code)
    if not c:
        raise HTTPException(404, "Course not found")
    ref = ensure_student_ref(db, user)
    if db.scalar(select(SimEnrollment).where(SimEnrollment.student_ref == ref, SimEnrollment.course_code == code)):
        raise HTTPException(409, "You are already enrolled in this course.")
    db.add(SimPayment(student_ref=ref, course_code=code, amount_inr=c["price_inr"], status="success", paid_at=datetime.now(timezone.utc)))
    db.add(SimEnrollment(student_ref=ref, course_code=code, access_status="active"))
    db.commit()
    return {"enrolled": True, "simulated_payment": True, "amount_inr": c["price_inr"]}


# ------------------------------------------------------------------ lessons / playback
def _lesson(lesson_id: str):
    hit = cat.LESSON_INDEX.get(lesson_id)
    if not hit:
        raise HTTPException(404, "Lesson not found")
    return hit


@router.get("/lessons/{lesson_id}")
def lesson(lesson_id: str, user: User = Depends(current_user)):
    code, l = _lesson(lesson_id)
    return {"course": _course_card(cat.COURSE_BY_CODE[code]), "lesson": l, "modules": cat.COURSE_BY_CODE[code]["modules"]}


@router.get("/lessons/{lesson_id}/playback")
def playback(lesson_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Authorises playback from the course-access state. A 403 here is a *real* consequence of account data."""
    code, l = _lesson(lesson_id)
    if not l.get("preview"):
        acc = course_access(db, user, code)
        if not acc.allowed:
            raise HTTPException(403, detail={"code": acc.code, "message": acc.message})
    return {"stream_url": f"/api/v1/platform/media/{lesson_id}?t={media.sign(lesson_id, user.id)}", "title": l["title"],
            "minutes": l["minutes"], "demo_video": media.is_demo(lesson_id)}


@router.get("/media/{lesson_id}")
def stream(lesson_id: str, t: str):
    if not media.verify(t, lesson_id):
        raise HTTPException(403, "Invalid or expired media token")
    asset = media.asset_for(lesson_id)
    if not asset.exists():
        raise HTTPException(404, "Media file is unavailable")
    return FileResponse(asset, media_type="video/mp4")  # Starlette serves HTTP Range requests


# ------------------------------------------------------------------ catalogue pages
@router.get("/roadmaps")
def roadmaps():
    return {"items": [{k: v for k, v in r.items() if k != "steps"} | {"step_count": len(r["steps"])} for r in cat.ROADMAPS], "notice": cat.DEMO_NOTICE}


@router.get("/roadmaps/{slug}")
def roadmap(slug: str):
    r = next((x for x in cat.ROADMAPS if x["slug"] == slug), None)
    if not r:
        raise HTTPException(404, "Roadmap not found")
    return {**r, "course_cards": [_course_card(cat.COURSE_BY_CODE[c]) for c in r["courses"]]}


@router.get("/tests")
def tests():
    return {"items": [{"code": t["code"], "title": t["title"], "minutes": t["minutes"], "level": t["level"], "questions": len(t["questions"])} for t in cat.TESTS]}


@router.get("/events")
def events(type: str | None = None):
    return {"items": [e for e in cat.EVENTS if not type or e["type"].lower() == type.lower()], "notice": cat.DEMO_NOTICE}


@router.get("/jobs")
def jobs(type: str | None = None, q: str | None = None):
    out = cat.JOBS
    if type:
        out = [j for j in out if j["type"].lower() == type.lower()]
    if q:
        ql = q.lower()
        out = [j for j in out if ql in j["title"].lower() or ql in j["company"].lower() or any(ql in s.lower() for s in j["skills"])]
    return {"items": out, "notice": cat.DEMO_NOTICE}


# ------------------------------------------------------------------ per-user markers
KINDS = {"event_registration", "job_save", "job_apply", "roadmap_follow", "lesson_done", "prep_done"}


class ItemIn(BaseModel):
    kind: str
    ref: str = Field(min_length=1, max_length=120)


@router.get("/items")
def items(kind: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(UserItem).where(UserItem.user_id == user.id)
    if kind:
        q = q.where(UserItem.kind == kind)
    return {"items": [{"kind": i.kind, "ref": i.ref, "at": i.created_at} for i in db.scalars(q.order_by(UserItem.created_at.desc()).limit(500))]}


@router.post("/items", status_code=201)
def add_item(body: ItemIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.kind not in KINDS:
        raise HTTPException(422, "Unknown item kind")
    if not db.scalar(select(UserItem).where(UserItem.user_id == user.id, UserItem.kind == body.kind, UserItem.ref == body.ref)):
        db.add(UserItem(user_id=user.id, kind=body.kind, ref=body.ref))
        db.commit()
    return {"ok": True}


@router.delete("/items", status_code=204)
def remove_item(kind: str, ref: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(UserItem).where(UserItem.user_id == user.id, UserItem.kind == kind, UserItem.ref == ref))
    if row:
        db.delete(row)
        db.commit()


# ------------------------------------------------------------------ dashboard
@router.get("/me/dashboard")
def dashboard(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ref = user.techsnap_student_ref
    enrolments = []
    if ref:
        for e in db.scalars(select(SimEnrollment).where(SimEnrollment.student_ref == ref)):
            c = cat.COURSE_BY_CODE.get(e.course_code)
            if c:
                done = db.scalar(select(func.count()).select_from(UserItem).where(
                    UserItem.user_id == user.id, UserItem.kind == "lesson_done", UserItem.ref.like(f"{e.course_code}-%")))
                enrolments.append({"course": _course_card(c), "done": done or 0, "total": c["lesson_count"]})
    attempts = db.scalars(select(TestAttempt).where(TestAttempt.user_id == user.id).order_by(TestAttempt.created_at.desc()).limit(10)).all()
    resumes = db.scalars(select(ResumeJob).where(ResumeJob.user_id == user.id).order_by(ResumeJob.created_at.desc()).limit(5)).all()
    counts = dict(db.execute(select(UserItem.kind, func.count()).where(UserItem.user_id == user.id).group_by(UserItem.kind)).all())
    return {"profile": {"name": user.name, "email": user.email, "language": user.language_pref, "record": ref or "not yet enrolled"},
            "enrolments": enrolments,
            "tests": [{"id": str(a.id), "code": a.test_code, "title": cat.TEST_BY_CODE[a.test_code]["title"], "status": a.status, "score": a.score,
                       "total": a.total, "at": a.created_at} for a in attempts],
            "resumes": [{"id": str(r.id), "status": r.status, "at": r.created_at} for r in resumes],
            "counts": counts, "simulated": True}


# ------------------------------------------------------------------ community
class PostIn(BaseModel):
    title: str = Field(default="", max_length=160)
    body: str = Field(min_length=2, max_length=2000)
    tag: str = Field(default="general", max_length=32)


def _post_out(p: CommunityPost, author: str, liked: bool, replies: int = 0) -> dict:
    return {"id": str(p.id), "title": p.title, "body": p.body, "tag": p.tag, "likes": p.likes, "author": author, "created_at": p.created_at,
            "liked": liked, "replies": replies, "parent_id": str(p.parent_id) if p.parent_id else None}


@router.get("/community/posts")
def posts(tag: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(CommunityPost, User.name).join(User, User.id == CommunityPost.user_id).where(CommunityPost.parent_id.is_(None))
    if tag:
        q = q.where(CommunityPost.tag == tag)
    rows = db.execute(q.order_by(CommunityPost.created_at.desc()).limit(50)).all()
    liked = {r for r in db.scalars(select(PostLike.post_id).where(PostLike.user_id == user.id))}
    reply_counts = dict(db.execute(select(CommunityPost.parent_id, func.count()).where(CommunityPost.parent_id.is_not(None)).group_by(CommunityPost.parent_id)).all())
    return {"items": [_post_out(p, n, p.id in liked, reply_counts.get(p.id, 0)) for p, n in rows]}


@router.get("/community/posts/{post_id}")
def post_detail(post_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.get(CommunityPost, post_id)
    if not p:
        raise HTTPException(404, "Post not found")
    author = db.scalar(select(User.name).where(User.id == p.user_id))
    liked = {r for r in db.scalars(select(PostLike.post_id).where(PostLike.user_id == user.id))}
    rep = db.execute(select(CommunityPost, User.name).join(User, User.id == CommunityPost.user_id).where(CommunityPost.parent_id == p.id)
                     .order_by(CommunityPost.created_at)).all()
    return {**_post_out(p, author or "?", p.id in liked, len(rep)), "replies_list": [_post_out(r, n, r.id in liked) for r, n in rep]}


@router.post("/community/posts", status_code=201)
@limiter.limit("10/minute")
def create_post(request: Request, body: PostIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = CommunityPost(user_id=user.id, title=body.title.strip(), body=body.body.strip(), tag=body.tag)
    db.add(p)
    db.commit()
    return _post_out(p, user.name, False)


@router.post("/community/posts/{post_id}/replies", status_code=201)
@limiter.limit("20/minute")
def reply(request: Request, post_id: uuid.UUID, body: PostIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    parent = db.get(CommunityPost, post_id)
    if not parent or parent.parent_id:
        raise HTTPException(404, "Post not found")
    p = CommunityPost(user_id=user.id, parent_id=parent.id, body=body.body.strip(), tag=parent.tag)
    db.add(p)
    db.commit()
    return _post_out(p, user.name, False)


@router.post("/community/posts/{post_id}/like")
def like(post_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.get(CommunityPost, post_id)
    if not p:
        raise HTTPException(404, "Post not found")
    existing = db.scalar(select(PostLike).where(PostLike.user_id == user.id, PostLike.post_id == post_id))
    if existing:
        db.delete(existing)
        p.likes = max(0, p.likes - 1)
    else:
        db.add(PostLike(user_id=user.id, post_id=post_id))
        p.likes += 1
    db.commit()
    return {"likes": p.likes, "liked": existing is None}
