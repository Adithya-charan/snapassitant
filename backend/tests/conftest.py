import os, uuid
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def email():
    """A unique throwaway address; any user a test registers with it is deleted afterwards (the DB is shared dev data)."""
    addr = f"t-{uuid.uuid4().hex[:8]}@example.com"
    yield addr
    from sqlalchemy import delete

    from app.db.models import User
    from app.db.session import SessionLocal
    with SessionLocal() as db:
        db.execute(delete(User).where(User.email == addr))
        db.commit()
