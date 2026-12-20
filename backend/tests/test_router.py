"""Model router: no network. Providers are simulated by patching the single HTTP call, so these tests prove the ROUTING rules
(fallback, privacy, structured-output repair, health reporting), not the quality of any real model."""
import json

import httpx
import pytest
from pydantic import BaseModel

from app.config import Settings
from app.llm import router


def S(**kw) -> Settings:
    base = dict(database_url="postgresql+psycopg://x/x", groq_api_key="", gemini_api_key="", openrouter_api_key="", openrouter_model="",
                custom_llm_base_url="", custom_llm_api_key="", custom_llm_model="", default_model_id="gemma-local", allow_model_fallback=True,
                ollama_model="gemma3:1b", groq_model="openai/gpt-oss-120b", llm_provider="ollama", llm_model="", realtime_llm_provider="groq",
                realtime_llm_model="")
    base.update(kw)
    return Settings(_env_file=None, **base)


@pytest.fixture(autouse=True)
def clean():
    router.reset_state()
    yield
    router.reset_state()


@pytest.fixture()
def cfg(monkeypatch):
    def use(**kw):
        s = S(**kw)
        monkeypatch.setattr(router, "get_settings", lambda: s)
        return s
    return use


def test_gemma_is_always_registered_local_and_configured():
    for s in (S(), S(groq_api_key="k", gemini_api_key="g", default_model_id="gemini-flash")):
        p = router.registry(s)["gemma-local"]
        assert p.local and p.configured and p.model == "gemma3:1b"


def test_cloud_providers_report_awaiting_credentials_without_keys():
    reg = router.registry(S())
    assert [pid for pid, p in reg.items() if not p.configured] == ["groq", "gemini-flash", "gemini-pro", "openrouter", "custom"]
    h = router.health("gemini-flash", s=S())
    assert h.status == "not_configured" and "credentials" in h.detail.lower()


def test_text_only_gemma_is_not_marked_vision_capable():
    assert router.registry(S())["gemma-local"].vision is False
    assert router.registry(S(ollama_model="gemma3:4b"))["gemma-local"].vision is True


def test_default_is_gemma_until_the_operator_changes_it():
    assert router.default_id("main", S()) == "gemma-local"
    assert router.default_id("main", S(groq_api_key="k", default_model_id="groq")) == "groq"


def test_local_selection_never_falls_back_to_cloud():
    s = S(groq_api_key="k", gemini_api_key="g")
    assert router.candidates("main", "gemma-local", allow_fallback=True, s=s) == [("gemma-local", None)]
    assert router.candidates("main", None, allow_fallback=True, s=s) == [("gemma-local", None)]   # local DEFAULT is private too


def test_cloud_selection_falls_back_to_other_cloud_only_when_allowed():
    s = S(groq_api_key="k", gemini_api_key="g")
    chain = router.candidates("main", "groq", allow_fallback=True, s=s)
    assert chain[0] == ("groq", None) and ("gemini-flash", "groq") in chain and all(pid != "gemma-local" or fb for pid, fb in chain)
    assert router.candidates("main", "groq", allow_fallback=False, s=s) == [("groq", None)]
    assert router.candidates("main", "groq", allow_fallback=None, s=S(groq_api_key="k", gemini_api_key="g", allow_model_fallback=False)) == [("groq", None)]   # operator switch


def test_unknown_selection_uses_default_not_an_error():
    assert router.candidates("main", "nonsense", allow_fallback=None, s=S())[0] == ("gemma-local", None)


def test_unhealthy_fallback_target_is_skipped():
    s = S(groq_api_key="k", gemini_api_key="g")
    router._health["gemini-flash"] = router.Health("gemini-flash", "unavailable", 10, "down")
    assert "gemini-flash" not in [pid for pid, _ in router.candidates("main", "groq", allow_fallback=True, s=s)]


def test_ollama_down_with_local_selection_fails_loudly_and_never_calls_cloud(cfg, monkeypatch):
    cfg(groq_api_key="k", gemini_api_key="g")
    called = []

    def fake(p, *a, **k):
        called.append(p.id)
        raise router.LLMError("Gemma (local, Ollama) unreachable: ConnectError")
    monkeypatch.setattr(router, "_call_once", fake)
    with pytest.raises(router.LLMError):
        router.complete([{"role": "user", "content": "hi"}], selection="gemma-local")
    assert called == ["gemma-local"]
    assert router.stats("gemma-local")["calls"] == 1 and router.stats("gemma-local")["ok_rate"] == 0.0


def test_cloud_failure_falls_back_and_discloses_it(cfg, monkeypatch):
    cfg(groq_api_key="k", gemini_api_key="g")

    def fake(p, *a, **k):
        if p.id == "groq":
            raise router.LLMError("Groq error 503")
        return "answer from gemini"
    monkeypatch.setattr(router, "_call_once", fake)
    r = router.complete([{"role": "user", "content": "hi"}], selection="groq")
    assert (r.provider, r.fallback_from, r.text) == ("gemini-flash", "groq", "answer from gemini")
    assert r.info()["fallback_from"] == "groq" and router.last_call()["provider"] == "gemini-flash"


class Out(BaseModel):
    score: int
    note: str


def test_structured_output_is_repaired_once(cfg, monkeypatch):
    cfg()
    replies = iter(["Sure! here you go: not json", json.dumps({"score": 7, "note": "ok"})])
    monkeypatch.setattr(router, "_call_once", lambda *a, **k: next(replies))
    r = router.complete([{"role": "user", "content": "x"}], selection="gemma-local", schema=Out)
    assert r.parsed == Out(score=7, note="ok")


def test_structured_output_that_never_validates_raises(cfg, monkeypatch):
    cfg()
    monkeypatch.setattr(router, "_call_once", lambda *a, **k: '{"score": "high"}')
    with pytest.raises(router.LLMError):
        router.complete([{"role": "user", "content": "x"}], selection="gemma-local", schema=Out)


def test_json_inside_code_fence_is_accepted(cfg, monkeypatch):
    cfg()
    monkeypatch.setattr(router, "_call_once", lambda *a, **k: '```json\n{"score": 3, "note": "n"}\n```')
    assert router.complete([{"role": "user", "content": "x"}], selection="gemma-local", schema=Out).parsed.score == 3


def _http(monkeypatch, fn):
    monkeypatch.setattr(router.httpx, "get", fn)


def test_health_reports_ollama_not_running(monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("refused")
    _http(monkeypatch, boom)
    h = router.health("gemma-local", force=True, s=S())
    assert h.status == "unavailable" and "ollama serve" in h.detail


def test_health_reports_model_not_pulled(monkeypatch):
    class R:
        status_code = 200
        def json(self): return {"models": [{"name": "llama3:8b"}]}
    _http(monkeypatch, lambda *a, **k: R())
    h = router.health("gemma-local", force=True, s=S())
    assert h.status == "model_missing" and "ollama pull gemma3:1b" in h.detail


def test_health_ok_and_cached(monkeypatch):
    calls = []

    class R:
        status_code = 200
        def json(self): return {"models": [{"name": "gemma3:1b"}]}
    _http(monkeypatch, lambda *a, **k: (calls.append(1), R())[1])
    assert router.health("gemma-local", force=True, s=S()).status == "available"
    router.health("gemma-local", s=S())
    assert len(calls) == 1     # second call served from the 30 s cache


def test_public_status_never_contains_keys(monkeypatch):
    secret = "sk-THIS-MUST-NEVER-LEAVE-THE-BACKEND"
    s = S(groq_api_key=secret, gemini_api_key=secret, openrouter_api_key=secret, openrouter_model="m", custom_llm_api_key=secret,
          custom_llm_base_url="http://x", custom_llm_model="m")
    monkeypatch.setattr(router.httpx, "get", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("x")))
    assert secret not in json.dumps(router.status_all(force=True, s=s))
