"""Strict Pydantic v2 schemas for API requests, responses, and Claude citations."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DocumentIngestRequest(BaseModel):
    """Request payload for ingesting or updating a Markdown document."""

    title: str = Field(..., min_length=1, max_length=255)
    source_path: str = Field(..., min_length=1, max_length=512)
    content: str = Field(..., min_length=1)
    doc_type: str = Field(default="runbook", min_length=1, max_length=64)


class DocumentResponse(BaseModel):
    """Serialized metadata for an ingested document."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    source_path: str
    doc_type: str
    chunk_count: int
    content_hash: str
    created_at: datetime
    updated_at: datetime


class DocumentIngestResponse(BaseModel):
    """Response returned after ingesting a document."""

    document: DocumentResponse
    chunks_created: int
    status: Literal["created", "updated", "unchanged"]


class DocumentListResponse(BaseModel):
    """Paginated/full list of ingested documents."""

    documents: list[DocumentResponse]
    total: int


class Citation(BaseModel):
    """A grounded source reference supporting a RAG answer."""

    document_id: str
    title: str
    source_path: str
    heading: str
    chunk_index: int
    relevance_score: float = Field(..., ge=0.0, le=1.0)
    excerpt: str


class QueryRequest(BaseModel):
    """Request payload for querying engineering docs via RAG."""

    question: str = Field(..., min_length=3, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)
    doc_type: str | None = Field(default=None, max_length=64)
    use_cache: bool = True


class QueryResponse(BaseModel):
    """Structured RAG response with grounded Claude answer and citations."""

    answer: str
    citations: list[Citation]
    confidence: Literal["high", "medium", "low", "none"]
    cache_hit: bool = False
    retrieval_mode: Literal["vector", "fts", "hybrid"] = "vector"
    latency_ms: float = 0.0


class AuditLogEntry(BaseModel):
    """Serialized audit log record."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    source: str
    tool_name: str
    query_text: str | None
    cache_hit: bool
    latency_ms: float
    status: str
    error_message: str | None
    created_at: datetime


class AuditLogListResponse(BaseModel):
    """List of recent tool call audit logs."""

    logs: list[AuditLogEntry]
    total: int


class HealthResponse(BaseModel):
    """Health check response reporting DB and Redis connectivity."""

    status: Literal["healthy", "degraded"]
    database: str
    redis: str
    version: str
