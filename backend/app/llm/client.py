"""Backwards-compatible entry point used by the orchestrator. Delegates to the model router."""
from __future__ import annotations

from app.llm.router import LLMError, LLMResult, complete, last_call  # noqa: F401  (re-exported)


def chat(messages: list[dict], *, role: str = "main", temperature: float = 0.2, max_tokens: int = 400,
         timeout: float = 120, selection: str | None = None) -> str:
    return complete(messages, role=role, selection=selection, temperature=temperature, max_tokens=max_tokens,
                    timeout=timeout).text
