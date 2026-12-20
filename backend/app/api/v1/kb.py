import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.common import staff
from app.db.models import KnowledgeChunk, KnowledgeDocument, User
from app.db.session import get_db
from app.deps import require_roles
from app.rag.embeddings import EmbeddingError
from app.rag.ingest import ingest_bytes
from app.rag.parsers import ParseError
from app.rag.retriever import retrieve

router = APIRouter(prefix="/kb", tags=["knowledge"])
MAX_UPLOAD = 5 * 1024 * 1024


class SearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    top_k: int = Field(default=5, ge=1, le=10)


@router.get("/documents")
def documents(user: User = Depends(staff), db: Session = Depends(get_db)):
    rows = db.execute(select(KnowledgeDocument, func.count(KnowledgeChunk.id)).outerjoin(KnowledgeChunk).group_by(KnowledgeDocument.id)
                      .order_by(KnowledgeDocument.title)).all()
    return [{"id": str(d.id), "title": d.title, "category": d.category, "status": d.status, "sample": d.is_sample, "chunks": n} for d, n in rows]


@router.post("/documents", status_code=201)
def upload(file: UploadFile = File(...), category: str | None = Form(default=None), user: User = Depends(require_roles("admin")),
           db: Session = Depends(get_db)):
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "File too large (max 5 MB)")
    safe = (file.filename or "upload").replace("\\", "/").split("/")[-1][:120]
    try:
        doc, status = ingest_bytes(db, safe, data, category=category, source_uri=f"upload/{safe}")
    except ParseError as e:
        raise HTTPException(422, str(e))
    except EmbeddingError as e:
        raise HTTPException(503, str(e))
    return {"id": str(doc.id), "title": doc.title, "status": status}


@router.post("/search")
def search(body: SearchIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    try:
        res = retrieve(db, body.query, top_k=body.top_k)
    except EmbeddingError as e:
        raise HTTPException(503, str(e))
    return [{"title": r.doc_title, "section": r.heading_path, "similarity": round(r.similarity, 3), "text": r.text, "chunk_id": r.chunk_id} for r in res]


@router.get("/chunks/{chunk_id}")
def chunk(chunk_id: uuid.UUID, user: User = Depends(staff), db: Session = Depends(get_db)):
    c = db.get(KnowledgeChunk, chunk_id)
    if not c:
        raise HTTPException(404, "Not found")
    d = db.get(KnowledgeDocument, c.document_id)
    return {"title": d.title, "section": c.heading_path, "text": c.text, "sample": d.is_sample}
