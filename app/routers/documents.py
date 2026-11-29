"""Document ingestion, listing, and deletion endpoints."""

import hashlib

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import Document, DocumentChunk
from app.schemas import (
    DocumentIngestRequest,
    DocumentIngestResponse,
    DocumentListResponse,
    DocumentResponse,
)
from app.services.cache import QueryCache
from app.services.chunker import chunk_markdown
from app.services.embeddings import EmbeddingService, get_embedding_service

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


def get_cache() -> QueryCache:
    """Dependency returning a QueryCache instance."""
    return QueryCache()


def ingest_document_record(
    db: Session,
    payload: DocumentIngestRequest,
    embedding_service: EmbeddingService,
    cache: QueryCache | None = None,
) -> DocumentIngestResponse:
    """Chunk, embed, and upsert a document into PostgreSQL, invalidating cache."""
    settings = get_settings()
    content_hash = hashlib.sha256(payload.content.encode("utf-8")).hexdigest()

    existing = (
        db.query(Document).filter(Document.source_path == payload.source_path).first()
    )
    if existing and existing.content_hash == content_hash:
        return DocumentIngestResponse(
            document=DocumentResponse.model_validate(existing),
            chunks_created=0,
            status="unchanged",
        )

    chunks = chunk_markdown(
        payload.content,
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
    )
    vectors = embedding_service.embed_texts([c.content for c in chunks]) if chunks else []

    if existing:
        existing.title = payload.title
        existing.doc_type = payload.doc_type
        existing.content_hash = content_hash
        existing.chunk_count = len(chunks)
        db.query(DocumentChunk).filter(DocumentChunk.document_id == existing.id).delete()
        doc = existing
        op_status = "updated"
    else:
        doc = Document(
            title=payload.title,
            source_path=payload.source_path,
            content_hash=content_hash,
            doc_type=payload.doc_type,
            chunk_count=len(chunks),
        )
        db.add(doc)
        db.flush()
        op_status = "created"

    for chunk_data, vec in zip(chunks, vectors, strict=True):
        db.add(
            DocumentChunk(
                document_id=doc.id,
                chunk_index=chunk_data.chunk_index,
                heading=chunk_data.heading,
                content=chunk_data.content,
                token_estimate=chunk_data.token_estimate,
                embedding=vec,
            )
        )

    db.commit()
    db.refresh(doc)

    if cache is not None:
        cache.invalidate_all()

    return DocumentIngestResponse(
        document=DocumentResponse.model_validate(doc),
        chunks_created=len(chunks),
        status=op_status,
    )


@router.post(
    "/ingest",
    response_model=DocumentIngestResponse,
    status_code=status.HTTP_201_CREATED,
)
def ingest_document(
    payload: DocumentIngestRequest,
    db: Session = Depends(get_db),
    embeddings: EmbeddingService = Depends(get_embedding_service),
    cache: QueryCache = Depends(get_cache),
) -> DocumentIngestResponse:
    """Ingest or update an engineering runbook or API specification."""
    return ingest_document_record(db, payload, embeddings, cache)


@router.get("", response_model=DocumentListResponse)
def list_documents(db: Session = Depends(get_db)) -> DocumentListResponse:
    """List all ingested documents ordered by most recently updated."""
    docs = db.query(Document).order_by(Document.updated_at.desc()).all()
    return DocumentListResponse(
        documents=[DocumentResponse.model_validate(d) for d in docs],
        total=len(docs),
    )


@router.delete("/{document_id}")
def delete_document(
    document_id: str,
    db: Session = Depends(get_db),
    cache: QueryCache = Depends(get_cache),
) -> dict[str, str | bool]:
    """Delete an ingested document and its chunks, then invalidate query cache."""
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{document_id}' not found.",
        )

    db.delete(doc)
    db.commit()
    cache.invalidate_all()
    return {"deleted": True, "document_id": document_id}
