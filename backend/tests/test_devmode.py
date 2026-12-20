"""Developer Mode scenarios run through the REAL detector -> diagnostic -> resolution -> verification code with real
DB, embeddings and (for the AI scenario) a real model health check. These are CONTROLLED tests, not production incidents."""
import pytest

from app.db.session import SessionLocal
from app.devmode import scenarios as sc


@pytest.fixture()
def db():
    with SessionLocal() as s:
        yield s
        sc.cleanup(s)


@pytest.mark.parametrize("sid", [s.id for s in sc.SCENARIOS if s.id != "ai_timeout"])
def test_scenario(db, sid):
    rep = sc.run(db, sid)
    assert rep["passed"], rep


def test_scenario_ai_timeout(db):
    from app.llm import router
    if router.health(router.default_id("main"), force=True).status != "available":
        pytest.skip("default model is down; the live health check would (correctly) report an outage")
    rep = sc.run(db, "ai_timeout")
    assert rep["passed"], rep
