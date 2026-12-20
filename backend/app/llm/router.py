"""Model router.

Providers (all optional except that Gemma-through-Ollama is always *registered*):
  gemma-local    Gemma via Ollama (local/offline)          <- never removed, always selectable
  groq           Groq-hosted model (OpenAI-compatible)
  gemini-flash   Google Gemini Flash (OpenAI-compatible endpoint)
  gemini-pro     Google Gemini Pro
  openrouter     OpenRouter
  custom         Any OpenAI-compatible endpoint

Rules:
  * An explicitly selected model is never replaced silently. If it fails, a fallback is used only when allowed,
    and the result says so (`fallback_from`). A *local* selection (Gemma) never falls back to a cloud provider:
    the student's text must not leave the machine unless they chose a cloud model.
  * Provider API keys stay on the server. Nothing here is serialised to the frontend except status.
  * Providers without credentials report `not_configured` ("awaiting credentials"). Nothing is faked.
"""
from __future__ import annotations

import json
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class StructuredOutputError(LLMError):
    pass


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    kind: str              # "ollama" | "openai"
    base_url: str
    model: str
    api_key: str
    local: bool
    vision: bool
    configured: bool
    group: str             # short description shown in settings

    def public(self) -> dict:
        return {"id": self.id, "label": self.label, "model": self.model or None, "local": self.local,
                "vision": self.vision, "configured": self.configured, "group": self.group}


@dataclass
class Health:
    provider: str
    status: str            # available | unavailable | model_missing | not_configured
    latency_ms: int | None
    detail: str
    checked_at: float = field(default_factory=time.time)


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    latency_ms: int
    fallback_from: str | None = None
    parsed: Any = None
    attempts: list[dict] = field(default_factory=list)

    def info(self) -> dict:
        return {"provider": self.provider, "model": self.model, "latency_ms": self.latency_ms,
                "fallback_from": self.fallback_from}


GEMMA_VISION_RE = re.compile(r"gemma3?:?(4b|12b|27b)|gemma-?3n|gemma4", re.I)  # 1b/270m Gemma 3 are text-only
FALLBACK_ORDER = ["gemini-flash", "groq", "openrouter", "custom", "gemini-pro", "gemma-local"]
_HEALTH_TTL = 30.0


def _ollama_root(base: str) -> str:
    return re.sub(r"/v1/?$", "", base.rstrip("/"))


def registry(s: Settings | None = None) -> dict[str, Provider]:
    s = s or get_settings()
    gemma_model = s.ollama_model or (s.llm_model if s.llm_provider == "ollama" and s.llm_model else "gemma3:1b")
    groq_model = s.llm_model if (s.llm_provider == "groq" and s.llm_model) else s.groq_model
    return {p.id: p for p in [
        Provider("gemma-local", "Gemma (local, Ollama)", "ollama", _ollama_root(s.ollama_base_url) + "/v1", gemma_model, "",
                 True, bool(GEMMA_VISION_RE.search(gemma_model)), True, "Runs on this machine. Works offline."),
        Provider("groq", "Groq", "openai", "https://api.groq.com/openai/v1", groq_model, s.groq_api_key,
                 False, False, bool(s.groq_api_key and groq_model), "Cloud, very fast."),
        Provider("gemini-flash", "Gemini Flash", "openai", "https://generativelanguage.googleapis.com/v1beta/openai",
                 s.gemini_flash_model, s.gemini_api_key, False, True, bool(s.gemini_api_key and s.gemini_flash_model),
                 "Cloud, fast and capable. Proposed default once a key is set."),
        Provider("gemini-pro", "Gemini Pro", "openai", "https://generativelanguage.googleapis.com/v1beta/openai",
                 s.gemini_pro_model, s.gemini_api_key, False, True, bool(s.gemini_api_key and s.gemini_pro_model),
                 "Cloud, for harder reasoning."),
        Provider("openrouter", "OpenRouter", "openai", "https://openrouter.ai/api/v1", s.openrouter_model,
                 s.openrouter_api_key, False, False, bool(s.openrouter_api_key and s.openrouter_model), "Cloud gateway."),
        Provider("custom", "Custom endpoint", "openai", s.custom_llm_base_url.rstrip("/"), s.custom_llm_model,
                 s.custom_llm_api_key, False, False, bool(s.custom_llm_base_url and s.custom_llm_model),
                 "Any OpenAI-compatible server."),
    ]}


def default_id(role: str = "main", s: Settings | None = None) -> str:
    s = s or get_settings()
    if role == "realtime":
        return "groq" if s.realtime_llm_provider == "groq" else "gemma-local"
    if s.default_model_id and s.default_model_id in registry(s):
        return s.default_model_id
    return "groq" if s.llm_provider == "groq" else "gemma-local"


def _resolve(pid: str, role: str, s: Settings) -> Provider:
    p = registry(s).get(pid)
    if not p:
        raise LLMError(f"Unknown model provider '{pid}'")
    if role == "realtime" and p.id == "groq" and s.realtime_llm_model:
        p = replace(p, model=s.realtime_llm_model, configured=bool(p.api_key))
    if role == "realtime" and p.id == "gemma-local" and s.realtime_llm_provider == "ollama" and s.realtime_llm_model:
        p = replace(p, model=s.realtime_llm_model)
    return p


# ---------------------------------------------------------------- performance bookkeeping (in-process, since start)
_lock = threading.Lock()
_calls: dict[str, deque] = {}
_health: dict[str, Health] = {}
_local = threading.local()


def _record(pid: str, ms: int, ok: bool, tin: int, tout: int) -> None:
    with _lock:
        _calls.setdefault(pid, deque(maxlen=300)).append((time.time(), ms, ok, tin, tout))


def stats(pid: str) -> dict:
    with _lock:
        rows = list(_calls.get(pid, []))
    if not rows:
        return {"calls": 0, "ok_rate": None, "p50_ms": None, "p95_ms": None, "tokens_in": 0, "tokens_out": 0}
    lat = sorted(r[1] for r in rows if r[2]) or [0]
    q = lambda f: lat[min(len(lat) - 1, int(len(lat) * f))]  # noqa: E731
    return {"calls": len(rows), "ok_rate": round(sum(1 for r in rows if r[2]) / len(rows), 3), "p50_ms": q(0.5),
            "p95_ms": q(0.95), "tokens_in": sum(r[3] for r in rows), "tokens_out": sum(r[4] for r in rows)}


def last_call() -> dict | None:
    """Info about the most recent completion on THIS thread (used to stamp which model answered)."""
    return getattr(_local, "last", None)


def reset_state() -> None:
    with _lock:
        _calls.clear()
        _health.clear()


def _est_tokens(text: str) -> int:
    return max(1, len(text) // 4)


# ---------------------------------------------------------------- health
def health(pid: str, *, force: bool = False, s: Settings | None = None) -> Health:
    s = s or get_settings()
    p = registry(s).get(pid)
    if not p:
        return Health(pid, "not_configured", None, "Unknown provider")
    if not p.configured:
        return Health(pid, "not_configured", None, "Awaiting credentials: no API key/model configured")
    cached = _health.get(pid)
    if cached and not force and time.time() - cached.checked_at < _HEALTH_TTL:
        return cached
    t0 = time.perf_counter()
    try:
        if p.kind == "ollama":
            r = httpx.get(_ollama_root(p.base_url) + "/api/tags", timeout=4)
            ms = int((time.perf_counter() - t0) * 1000)
            if r.status_code != 200:
                h = Health(pid, "unavailable", ms, f"Ollama answered HTTP {r.status_code}")
            else:
                names = {m.get("name", "") for m in r.json().get("models", [])}
                have = p.model in names or f"{p.model}:latest" in names or any(n.split(":")[0] == p.model for n in names if ":" not in p.model)
                h = Health(pid, "available" if have else "model_missing", ms,
                           "Ready" if have else f"Ollama is running but '{p.model}' is not pulled (ollama pull {p.model})")
        else:
            r = httpx.get(p.base_url + "/models", headers={"Authorization": f"Bearer {p.api_key}"} if p.api_key else {}, timeout=6)
            ms = int((time.perf_counter() - t0) * 1000)
            h = Health(pid, "available" if r.status_code == 200 else "unavailable", ms,
                       "Ready" if r.status_code == 200 else f"Provider answered HTTP {r.status_code}")
    except httpx.HTTPError as e:
        h = Health(pid, "unavailable", int((time.perf_counter() - t0) * 1000),
                   "Ollama is not running (start it with: ollama serve)" if p.kind == "ollama" else f"Unreachable: {type(e).__name__}")
    _health[pid] = h
    return h


def status_all(*, force: bool = False, s: Settings | None = None) -> list[dict]:
    out = []
    for p in registry(s).values():
        h = health(p.id, force=force, s=s)
        out.append({**p.public(), "status": h.status, "detail": h.detail, "latency_ms": h.latency_ms, "stats": stats(p.id)})
    return out


# ---------------------------------------------------------------- completion
def _call_once(p: Provider, messages: list[dict], temperature: float, max_tokens: int, timeout: float) -> str:
    if not p.configured:
        raise LLMError(f"{p.label} is not configured (awaiting credentials)")
    headers = {"Authorization": f"Bearer {p.api_key}"} if p.api_key else {}
    if p.id == "openrouter":
        headers["X-Title"] = "ResolveIQ"
    body = {"model": p.model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens, "stream": False}
    try:
        r = httpx.post(f"{p.base_url}/chat/completions", json=body, headers=headers, timeout=timeout)
    except httpx.HTTPError as e:
        raise LLMError(f"{p.label} unreachable: {type(e).__name__}") from e
    if r.status_code != 200:
        raise LLMError(f"{p.label} error {r.status_code}: {r.text[:160]}")
    try:
        return (r.json()["choices"][0]["message"]["content"] or "").strip()
    except (KeyError, IndexError, ValueError) as e:
        raise LLMError(f"{p.label} returned a malformed response") from e


def _parse_json(text: str, schema: type[T]) -> T:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise StructuredOutputError("No JSON object in model output")
    try:
        return schema.model_validate(json.loads(m.group(0)))
    except (json.JSONDecodeError, ValidationError) as e:
        raise StructuredOutputError(f"Model output failed validation: {str(e)[:160]}") from e


def candidates(role: str, selection: str | None, *, allow_fallback: bool | None, s: Settings) -> list[tuple[str, str | None]]:
    """Ordered [(provider_id, fallback_from)] to try."""
    reg = registry(s)
    allow = s.allow_model_fallback if allow_fallback is None else allow_fallback
    first = selection if selection in reg else default_id(role, s)
    chain: list[tuple[str, str | None]] = [(first, None)]
    if allow and not reg[first].local:  # local selections never leak to a cloud provider
        for pid in FALLBACK_ORDER:
            if pid != first and reg[pid].configured:
                h = _health.get(pid)
                if h and h.status != "available" and time.time() - h.checked_at < _HEALTH_TTL:
                    continue
                chain.append((pid, first))
    return chain


def complete(messages: list[dict], *, role: str = "main", selection: str | None = None, temperature: float = 0.2,
             max_tokens: int = 400, timeout: float = 120, schema: type[T] | None = None,
             allow_fallback: bool | None = None) -> LLMResult:
    s = get_settings()
    attempts: list[dict] = []
    last_err: Exception | None = None
    for pid, fb in candidates(role, selection, allow_fallback=allow_fallback, s=s):
        p = _resolve(pid, role, s)
        t0 = time.perf_counter()
        try:
            text = _call_once(p, messages, temperature, max_tokens, timeout)
            parsed = None
            if schema is not None:
                try:
                    parsed = _parse_json(text, schema)
                except StructuredOutputError:
                    fix = messages + [{"role": "assistant", "content": text[:1500]},
                                      {"role": "user", "content": "That was not valid. Reply with ONLY a JSON object matching this schema: "
                                       + json.dumps(schema.model_json_schema())[:1500]}]
                    text = _call_once(p, fix, 0.0, max_tokens, timeout)
                    parsed = _parse_json(text, schema)
            ms = int((time.perf_counter() - t0) * 1000)
            _record(p.id, ms, True, _est_tokens(json.dumps(messages)), _est_tokens(text))
            attempts.append({"provider": p.id, "ok": True, "ms": ms})
            res = LLMResult(text, p.id, p.model, ms, fb, parsed, attempts)
            _local.last = res.info()
            return res
        except LLMError as e:
            ms = int((time.perf_counter() - t0) * 1000)
            _record(p.id, ms, False, 0, 0)
            attempts.append({"provider": p.id, "ok": False, "ms": ms, "error": str(e)[:160]})
            last_err = e
            _health[p.id] = Health(p.id, "unavailable", ms, str(e)[:160])
    _local.last = None
    raise LLMError(str(last_err) if last_err else "No model available")
