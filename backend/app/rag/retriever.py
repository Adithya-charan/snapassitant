"""Hybrid retrieval: pgvector cosine + Postgres full-text, fused with Reciprocal Rank Fusion."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db.models import KnowledgeChunk, KnowledgeDocument
from app.rag.embeddings import embed_query

RRF_K = 60
CANDIDATES = 20
# Minimum cosine similarity for a chunk to count as relevant. Calibrated with tests/eval/run_eval.py.
MIN_SIMILARITY = 0.45


@dataclass
class Retrieved:
    chunk_id: str
    doc_title: str
    category: str
    heading_path: str
    step_id: str | None
    text: str
    similarity: float
    rrf: float
    is_sample: bool

    def source(self) -> dict:
        return {"chunk_id": self.chunk_id, "title": self.doc_title, "section": self.heading_path,
                "category": self.category, "sample": self.is_sample}


def retrieve(db: Session, query: str, *, top_k: int = 5, min_similarity: float | None = None,
             exclude_step_ids: set[str] | None = None, category: str | None = None) -> list[Retrieved]:
    thr = MIN_SIMILARITY if min_similarity is None else min_similarity
    qv = embed_query(query)
    dist = KnowledgeChunk.embedding.cosine_distance(qv)

    base = select(KnowledgeChunk.id, (1 - dist).label("sim")).where(KnowledgeChunk.embedding.is_not(None))
    if category:
        base = base.join(KnowledgeDocument).where(KnowledgeDocument.category == category)
    vec_rows = db.execute(base.order_by(dist).limit(CANDIDATES)).all()

    tsq = func.websearch_to_tsquery("english", query)
    fts = select(KnowledgeChunk.id).where(KnowledgeChunk.tsv.op("@@")(tsq))
    if category:
        fts = fts.join(KnowledgeDocument).where(KnowledgeDocument.category == category)
    fts_ids = [r[0] for r in db.execute(fts.order_by(func.ts_rank_cd(KnowledgeChunk.tsv, tsq).desc()).limit(CANDIDATES))]

    scores: dict = {}
    sims = {r.id: float(r.sim) for r in vec_rows}
    for rank, r in enumerate(vec_rows):
        scores[r.id] = scores.get(r.id, 0) + 1 / (RRF_K + rank + 1)
    for rank, cid in enumerate(fts_ids):
        scores[cid] = scores.get(cid, 0) + 1 / (RRF_K + rank + 1)
    missing = [c for c in fts_ids if c not in sims]
    if missing:  # FTS hits outside the vector top-N still need a similarity for thresholding
        for row in db.execute(select(KnowledgeChunk.id, (1 - KnowledgeChunk.embedding.cosine_distance(qv)).label("sim"))
                              .where(KnowledgeChunk.id.in_(missing))):
            sims[row.id] = float(row.sim)

    ordered = sorted(scores, key=lambda c: scores[c], reverse=True)
    ordered = [c for c in ordered if sims.get(c, 0.0) >= thr]
    if not ordered:
        return []
    rows = {c.id: (c, d) for c, d in db.execute(
        select(KnowledgeChunk, KnowledgeDocument).join(KnowledgeDocument).where(KnowledgeChunk.id.in_(ordered)))}
    out: list[Retrieved] = []
    for cid in ordered:
        ch, doc = rows[cid]
        if exclude_step_ids and ch.step_id in exclude_step_ids:
            continue
        out.append(Retrieved(str(ch.id), doc.title, doc.category, ch.heading_path, ch.step_id, ch.text,
                             sims[cid], scores[cid], doc.is_sample))
        if len(out) >= top_k:
            break
    return out
