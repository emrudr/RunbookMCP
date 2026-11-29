"""SQLAlchemy ORM models for documents, vector chunks, and audit logs."""

from datetime import datetime, timezone
import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    TypeDecorator,
)
from sqlalchemy.orm import relationship

from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_uuid() -> str:
    return str(uuid.uuid4())


class EmbeddingVector(TypeDecorator):
    """Uses pgvector Vector(384) on PostgreSQL and JSON on SQLite for offline tests."""

    impl = Vector(384)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(Vector(384))
        return dialect.type_descriptor(JSON())


class Document(Base):
    """Represents an ingested engineering runbook or API specification."""

    __tablename__ = "documents"

    id = Column(String(36), primary_key=True, default=_new_uuid)
    title = Column(String(255), nullable=False)
    source_path = Column(String(512), unique=True, nullable=False, index=True)
    content_hash = Column(String(64), nullable=False)
    doc_type = Column(String(64), nullable=False, default="runbook")
    chunk_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    chunks = relationship(
        "DocumentChunk",
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="DocumentChunk.chunk_index",
    )


class DocumentChunk(Base):
    """Semantic chunk of a document with its 384-dim FastEmbed vector."""

    __tablename__ = "document_chunks"

    id = Column(String(36), primary_key=True, default=_new_uuid)
    document_id = Column(
        String(36),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_index = Column(Integer, nullable=False)
    heading = Column(String(512), nullable=False, default="")
    content = Column(Text, nullable=False)
    token_estimate = Column(Integer, nullable=False, default=0)
    embedding = Column(EmbeddingVector, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)

    document = relationship("Document", back_populates="chunks")


class ToolCallLog(Base):
    """Audit log entry for every REST API query and MCP tool invocation."""

    __tablename__ = "tool_call_logs"

    id = Column(String(36), primary_key=True, default=_new_uuid)
    source = Column(String(32), nullable=False, default="api")
    tool_name = Column(String(128), nullable=False, index=True)
    query_text = Column(Text, nullable=True)
    cache_hit = Column(Boolean, nullable=False, default=False)
    latency_ms = Column(Float, nullable=False, default=0.0)
    status = Column(String(32), nullable=False, default="success")
    error_message = Column(Text, nullable=True)
    metadata_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, index=True)
