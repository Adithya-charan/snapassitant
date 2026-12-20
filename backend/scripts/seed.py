"""Seed dev data. Passwords come from env (.env), never hard-coded.
All 'sim_*' rows are SIMULATED Techsnap platform data."""
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.models import Agent, AgentAvailability, CommunityPost, SimEnrollment, SimPayment, SimStudent, User  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402


def main() -> None:
    s = get_settings()
    with SessionLocal() as db:
        def user(email, name, role, pw, ref=None):
            u = db.scalar(select(User).where(User.email == email))
            if not u:
                u = User(email=email, name=name, role=role, password_hash=hash_password(pw), techsnap_student_ref=ref)
                db.add(u)
                db.flush()
            return u

        for i, nm in enumerate(["Meera Nair", "Rahul Verma"], 1):
            u = user(f"agent{i}@demo.example.com", nm, "agent", s.seed_agent_password)
            if not db.scalar(select(Agent).where(Agent.user_id == u.id)):
                a = Agent(user_id=u.id, display_name=nm, skills=["payments", "access"])
                db.add(a)
                db.flush()
                db.add(AgentAvailability(agent_id=a.id, status="offline"))
        user("admin@demo.example.com", "Admin", "admin", s.seed_agent_password)

        students = [
            ("TS-1001", "student1@demo.example.com", "Ananya Rao", "success", "not_granted"),
            ("TS-1002", "student2@demo.example.com", "Karthik Reddy", "pending", "not_granted"),
        ]
        for ref, email, name, pay, access in students:
            user(email, name, "student", s.seed_student_password, ref)
            if not db.scalar(select(SimStudent).where(SimStudent.ref == ref)):
                db.add(SimStudent(ref=ref, email=email, name=name))
                db.flush()
                db.add(SimPayment(student_ref=ref, course_code="FULLSTACK-101", amount_inr=4999,
                                  status=pay, paid_at=datetime.now(timezone.utc)))
                db.add(SimEnrollment(student_ref=ref, course_code="FULLSTACK-101", access_status=access))
        # sample community discussion (clearly labelled), so the page is not empty on first run
        if not db.scalar(select(CommunityPost).limit(1)):
            author = db.scalar(select(User).where(User.email == "student2@demo.example.com"))
            if author:
                for title, body, tag in [
                    ("[Sample] How do you stay consistent with a 16-week course?", "I keep dropping off in week 6. What worked for you? (Sample post for the demo.)", "general"),
                    ("[Sample] Array vs linked list in interviews", "Which one do interviewers actually expect you to pick, and why? (Sample post for the demo.)", "help"),
                    ("[Sample] Built a to-do app with React: feedback welcome", "Sharing my first project after module 3. Looking for code-review tips. (Sample post for the demo.)", "projects"),
                ]:
                    db.add(CommunityPost(user_id=author.id, title=title, body=body, tag=tag))
        db.commit()
    print("Seeded agents, admin, simulated students and sample community posts.")


if __name__ == "__main__":
    main()
