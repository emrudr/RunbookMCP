"""RAG retrieval (pgvector cosine + PostgreSQL FTS fallback) and Claude API synthesis."""

from dataclasses import dataclass
import json
import logging
import time
from typing import Literal

import anthropic
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Document, DocumentChunk
from app.schemas import Citation, QueryRequest, QueryResponse
from app.services.cache import QueryCache
from app.services.embeddings import EmbeddingService, get_embedding_service

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are RunbookMCP, an internal engineering documentation assistant.
Answer the user's question strictly using ONLY the provided runbook excerpts.
- Cite every factual claim using the source numbers provided (e.g. [Source 1]).
- If the excerpts do not contain enough information, say so clearly and set confidence to "low" or "none".
- Never invent commands, endpoints, config keys, or procedures not present in the excerpts."""

_ANSWER_TOOL = {
    "name": "submit_rag_answer",
    "description": "Submit the grounded engineering answer with citations and confidence.",
    "input_schema": {
        "type": "object",
        "properties": {
            "answer": {
                "type": "string",
                "description": "Clear, concise technical answer grounded in the provided sources.",
            },
            "cited_source_numbers": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "1-based indices of the sources directly used in the answer.",
            },
            "confidence": {
                "type": "string",
                "enum": ["high", "medium", "low", "none"],
                "description": "Confidence level based on how completely the sources answer the question.",
            },
        },
        "required": ["answer", "cited_source_numbers", "confidence"],
    },
}


@dataclass(frozen=True)
class RetrievedChunk:
    """A document chunk retrieved via vector or full-text search."""

    document_id: str
    title: str
    source_path: str
    heading: str
    chunk_index: int
    content: str
    score: float


class RAGService:
    """Coordinates retrieval, Redis caching, and grounded Claude generation."""

    def __init__(
        self,
        anthropic_client: anthropic.Anthropic | None = None,
        embedding_service: EmbeddingService | None = None,
        cache: QueryCache | None = None,
    ) -> None:
        settings = get_settings()
        self.settings = settings
        self._client = anthropic_client
        self.embeddings = embedding_service or get_embedding_service()
        self.cache = cache or QueryCache()

    @property
    def client(self) -> anthropic.Anthropic:
        """Lazy-initialize the official Anthropic SDK client."""
        if self._client is None:
            if not self.settings.anthropic_api_key:
                raise RuntimeError("ANTHROPIC_API_KEY is not configured.")
            self._client = anthropic.Anthropic(api_key=self.settings.anthropic_api_key)
        return self._client

    def retrieve_chunks(
        self,
        db: Session,
        question: str,
        top_k: int = 5,
        doc_type: str | None = None,
    ) -> tuple[list[RetrievedChunk], Literal["vector", "fts", "hybrid"]]:
        """Retrieve relevant chunks via pgvector cosine similarity with FTS fallback."""
        dialect = db.bind.dialect.name if db.bind is not None else "postgresql"

        if dialect == "postgresql":
            vector_hits = self._vector_search_pg(db, question, top_k=top_k, doc_type=doc_type)
            if vector_hits:
                return vector_hits, "vector"

            fts_hits = self._fts_search_pg(db, question, top_k=top_k, doc_type=doc_type)
            return fts_hits, "fts"

        # Non-PostgreSQL (e.g. SQLite in offline tests): keyword fallback
        return self._keyword_search_fallback(db, question, top_k=top_k, doc_type=doc_type), "fts"

    def _vector_search_pg(
        self,
        db: Session,
        question: str,
        top_k: int,
        doc_type: str | None,
    ) -> list[RetrievedChunk]:
        query_vec = self.embeddings.embed_query(question)
        if not query_vec:
            return []

        similarity = (1.0 - DocumentChunk.embedding.cosine_distance(query_vec)).label("score")
        stmt = (
            db.query(DocumentChunk, Document, similarity)
            .join(Document, DocumentChunk.document_id == Document.id)
            .filter(DocumentChunk.embedding.isnot(None))
        )
        if doc_type:
            stmt = stmt.filter(Document.doc_type == doc_type)

        rows = stmt.order_by(similarity.desc()).limit(top_k).all()
        threshold = self.settings.similarity_threshold
        return [
            RetrievedChunk(
                document_id=doc.id,
                title=doc.title,
                source_path=doc.source_path,
                heading=chunk.heading,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                score=max(0.0, min(1.0, float(score))),
            )
            for chunk, doc, score in rows
            if float(score) >= threshold
        ]

    def _fts_search_pg(
        self,
        db: Session,
        question: str,
        top_k: int,
        doc_type: str | None,
    ) -> list[RetrievedChunk]:
        ts_vec = func.to_tsvector("english", DocumentChunk.content)
        ts_query = func.plainto_tsquery("english", question)
        rank = func.ts_rank(ts_vec, ts_query).label("rank")

        stmt = (
            db.query(DocumentChunk, Document, rank)
            .join(Document, DocumentChunk.document_id == Document.id)
            .filter(ts_vec.op("@@")(ts_query))
        )
        if doc_type:
            stmt = stmt.filter(Document.doc_type == doc_type)

        rows = stmt.order_by(rank.desc()).limit(top_k).all()
        return [
            RetrievedChunk(
                document_id=doc.id,
                title=doc.title,
                source_path=doc.source_path,
                heading=chunk.heading,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                score=max(0.0, min(1.0, float(score))),
            )
            for chunk, doc, score in rows
        ]

    def _keyword_search_fallback(
        self,
        db: Session,
        question: str,
        top_k: int,
        doc_type: str | None,
    ) -> list[RetrievedChunk]:
        """Simple keyword overlap search used when running against SQLite in tests."""
        stmt = db.query(DocumentChunk, Document).join(
            Document, DocumentChunk.document_id == Document.id
        )
        if doc_type:
            stmt = stmt.filter(Document.doc_type == doc_type)

        terms = [t.lower() for t in question.split() if len(t) > 2]
        scored: list[RetrievedChunk] = []
        for chunk, doc in stmt.all():
            lowered = chunk.content.lower()
            hits = sum(1 for t in terms if t in lowered)
            if hits > 0 or not terms:
                score = min(1.0, hits / max(1, len(terms)))
                scored.append(
                    RetrievedChunk(
                        document_id=doc.id,
                        title=doc.title,
                        source_path=doc.source_path,
                        heading=chunk.heading,
                        chunk_index=chunk.chunk_index,
                        content=chunk.content,
                        score=round(score, 4),
                    )
                )
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:top_k]

    def generate_answer(
        self,
        question: str,
        chunks: list[RetrievedChunk],
    ) -> tuple[str, list[Citation], Literal["high", "medium", "low", "none"]]:
        """Call Claude API with retrieved chunks and return grounded answer + citations."""
        if not chunks:
            return (
                "I could not find relevant information in the ingested engineering runbooks.",
                [],
                "none",
            )

        context_blocks = [
            (
                f"[Source {i}] Title: {c.title} | Path: {c.source_path} | "
                f"Section: {c.heading or 'General'} (score={c.score:.2f})\n{c.content}"
            )
            for i, c in enumerate(chunks, start=1)
        ]
        user_prompt = (
            "Engineering Runbook Excerpts:\n\n"
            + "\n\n---\n\n".join(context_blocks)
            + f"\n\nQuestion: {question}"
        )

        message = self.client.messages.create(
            model=self.settings.anthropic_model,
            max_tokens=1024,
            temperature=0.0,
            system=_SYSTEM_PROMPT,
            tools=[_ANSWER_TOOL],
            tool_choice={"type": "tool", "name": "submit_rag_answer"},
            messages=[{"role": "user", "content": user_prompt}],
        )

        payload = self._extract_structured_payload(message)
        answer = payload.get("answer", "")
        confidence = payload.get("confidence", "medium")
        if confidence not in ("high", "medium", "low", "none"):
            confidence = "medium"

        cited_nums = payload.get("cited_source_numbers") or list(range(1, len(chunks) + 1))
        citations: list[Citation] = []
        seen: set[int] = set()
        for num in cited_nums:
            if isinstance(num, int) and 1 <= num <= len(chunks) and num not in seen:
                seen.add(num)
                c = chunks[num - 1]
                citations.append(
                    Citation(
                        document_id=c.document_id,
                        title=c.title,
                        source_path=c.source_path,
                        heading=c.heading,
                        chunk_index=c.chunk_index,
                        relevance_score=round(c.score, 4),
                        excerpt=c.content[:240],
                    )
                )

        return answer, citations, confidence

    @staticmethod
    def _extract_structured_payload(message: object) -> dict:
        """Extract tool_use input or JSON text block from an Anthropic Message."""
        for block in getattr(message, "content", []):
            if getattr(block, "type", None) == "tool_use":
                return dict(getattr(block, "input", {}) or {})
            if getattr(block, "type", None) == "text":
                text = getattr(block, "text", "")
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    return {"answer": text, "confidence": "medium", "cited_source_numbers": []}
        return {"answer": "", "confidence": "none", "cited_source_numbers": []}

    def answer_query(self, db: Session, request: QueryRequest) -> QueryResponse:
        """Execute full cached RAG pipeline: cache lookup -> retrieve -> Claude -> cache set."""
        started = time.perf_counter()
        cache_key = self.cache.make_cache_key(
            request.question, request.top_k, request.doc_type
        )

        if request.use_cache:
            cached = self.cache.get(cache_key)
            if cached is not None:
                elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
                return QueryResponse(
                    answer=cached["answer"],
                    citations=[Citation(**c) for c in cached["citations"]],
                    confidence=cached["confidence"],
                    cache_hit=True,
                    retrieval_mode=cached.get("retrieval_mode", "vector"),
                    latency_ms=elapsed_ms,
                )

        chunks, mode = self.retrieve_chunks(
            db, request.question, top_k=request.top_k, doc_type=request.doc_type
        )
        answer, citations, confidence = self.generate_answer(request.question, chunks)
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)

        response = QueryResponse(
            answer=answer,
            citations=citations,
            confidence=confidence,
            cache_hit=False,
            retrieval_mode=mode,
            latency_ms=elapsed_ms,
        )

        if request.use_cache and citations:
            self.cache.set(
                cache_key,
                {
                    "answer": response.answer,
                    "citations": [c.model_dump() for c in response.citations],
                    "confidence": response.confidence,
                    "retrieval_mode": response.retrieval_mode,
                },
            )

        return response
