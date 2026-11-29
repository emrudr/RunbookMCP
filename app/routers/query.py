"""RAG query endpoint with Redis caching, Claude citations, and audit logging."""

import time

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import QueryRequest, QueryResponse
from app.services.audit import log_tool_call
from app.services.rag import RAGService

router = APIRouter(prefix="/api/v1", tags=["query"])


def get_rag_service() -> RAGService:
    """Dependency returning a RAGService instance."""
    return RAGService()


@router.post("/query", response_model=QueryResponse)
def query_runbooks(
    payload: QueryRequest,
    db: Session = Depends(get_db),
    rag: RAGService = Depends(get_rag_service),
) -> QueryResponse:
    """Answer an engineering question using cached pgvector RAG and Claude."""
    started = time.perf_counter()
    try:
        response = rag.answer_query(db, payload)
        log_tool_call(
            db,
            source="api",
            tool_name="post_query",
            query_text=payload.question,
            cache_hit=response.cache_hit,
            latency_ms=response.latency_ms,
            status="success",
            metadata={
                "retrieval_mode": response.retrieval_mode,
                "citation_count": len(response.citations),
                "confidence": response.confidence,
            },
        )
        return response
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        log_tool_call(
            db,
            source="api",
            tool_name="post_query",
            query_text=payload.question,
            cache_hit=False,
            latency_ms=elapsed_ms,
            status="error",
            error_message=str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Query failed: {exc}",
        ) from exc
