"""Ingestion: parse -> clean -> chunk -> embed -> store. Idempotent by content hash."""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import KnowledgeChunk, KnowledgeDocument
from app.rag.chunker import chunk_markdown, split_frontmatter
from app.rag.embeddings import embed_documents
from app.rag.parsers import parse_bytes


def ingest_bytes(db: Session, name: str, data: bytes, *, category: str | None = None,
                 source_uri: str | None = None, is_sample: bool = False) -> tuple[KnowledgeDocument, str]:
    """Returns (document, status) with status in {created, updated, unchanged}."""
    text = parse_bytes(name, data)
    digest = hashlib.sha256(text.encode()).hexdigest()
    source_uri = source_uri or name

    existing = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.source_uri == source_uri))
    if existing and existing.content_hash == digest and existing.status == "ingested":
        return existing, "unchanged"

    parsed = split_frontmatter(text)
    title = parsed.meta.get("title") or Path(name).stem.replace("-", " ").title()
    cat = category or parsed.meta.get("category", "general")
    sample = is_sample or parsed.meta.get("sample") == "true"
    chunks = chunk_markdown(parsed.body, title)
    if not chunks:
        raise ValueError("Document produced no chunks")

    vectors = embed_documents([f"{c.heading_path}\n{c.text}" for c in chunks])  # embed before touching the DB

    status = "created"
    if existing:
        db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == existing.id))
        doc, status = existing, "updated"
    else:
        doc = KnowledgeDocument(source_uri=source_uri, title=title, category=cat, content_hash=digest)
        db.add(doc)
    doc.title, doc.category, doc.content_hash, doc.is_sample, doc.status = title, cat, digest, sample, "ingested"
    db.flush()
    for c, v in zip(chunks, vectors):
        db.add(KnowledgeChunk(document_id=doc.id, ordinal=c.ordinal, heading_path=c.heading_path, text=c.text,
                              step_id=c.step_id, token_count=c.token_count, embedding=v))
    db.commit()
    return doc, status


def ingest_directory(db: Session, directory: Path) -> dict[str, str]:
    results = {}
    for f in sorted(directory.iterdir()):
        if f.suffix.lower() in {".md", ".txt", ".pdf", ".html", ".docx"}:
            try:
                _, st = ingest_bytes(db, f.name, f.read_bytes(), source_uri=f"kb/{f.name}")
            except Exception as e:  # noqa: BLE001 - report per file, keep going
                db.rollback()
                st = f"failed: {e}"
            results[f.name] = st
    return results


if __name__ == "__main__":
    from app.db.session import SessionLocal

    root = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[3] / "knowledge_base")
    with SessionLocal() as s:
        for k, v in ingest_directory(s, root).items():
            print(f"{k:42s} {v}")
