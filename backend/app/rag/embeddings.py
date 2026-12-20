"""Embedding provider (Ollama). Independent of the generation model."""
from __future__ import annotations

from functools import lru_cache

import httpx

from app.config import get_settings

DOC_PREFIX = "title: none | text: "          # embeddinggemma document prompt
QUERY_PREFIX = "task: search result | query: "  # embeddinggemma query prompt


class EmbeddingError(RuntimeError):
    pass


def _base() -> str:
    # settings.ollama_base_url ends with /v1 (OpenAI-compat); native API lives one level up.
    return get_settings().ollama_base_url.removesuffix("/v1").rstrip("/")


def _embed(inputs: list[str]) -> list[list[float]]:
    s = get_settings()
    try:
        r = httpx.post(f"{_base()}/api/embed", json={"model": s.embedding_model, "input": inputs}, timeout=120)
    except httpx.HTTPError as e:
        raise EmbeddingError(f"Embedding service unreachable: {e}") from e
    if r.status_code != 200:
        raise EmbeddingError(f"Embedding failed ({r.status_code}): {r.text[:200]}")
    vecs = r.json()["embeddings"]
    if vecs and len(vecs[0]) != s.embedding_dim:
        raise EmbeddingError(f"Embedding dim {len(vecs[0])} != configured EMBEDDING_DIM {s.embedding_dim}")
    return vecs


def embed_documents(texts: list[str], batch: int = 8) -> list[list[float]]:
    out: list[list[float]] = []
    for i in range(0, len(texts), batch):
        out += _embed([DOC_PREFIX + t for t in texts[i : i + batch]])
    return out


@lru_cache(maxsize=512)
def _embed_query_cached(text: str) -> tuple[float, ...]:
    return tuple(_embed([QUERY_PREFIX + text])[0])


def embed_query(text: str) -> list[float]:
    return list(_embed_query_cached(text))
