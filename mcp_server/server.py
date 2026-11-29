"""FastMCP server exposing engineering runbook search, RAG Q&A, resources, and prompts."""

from contextlib import contextmanager
import time
from typing import Any

from mcp.server.fastmcp import FastMCP
from sqlalchemy.orm import Session

from app.database import SessionLocal, init_db
from app.models import Document, DocumentChunk
from app.schemas import QueryRequest
from app.services.audit import log_tool_call
from app.services.rag import RAGService

mcp = FastMCP("RunbookMCP")

_rag_service: RAGService | None = None


def get_mcp_rag_service() -> RAGService:
    """Return a shared RAGService instance for MCP tool calls."""
    global _rag_service
    if _rag_service is None:
        _rag_service = RAGService()
    return _rag_service


@contextmanager
def _db_session():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@mcp.tool()
def search_runbooks(
    query: str,
    top_k: int = 5,
    doc_type: str | None = None,
) -> dict[str, Any]:
    """Search ingested engineering runbooks and API docs using pgvector + FTS fallback.

    Args:
        query: Natural language search query or keywords.
        top_k: Maximum number of matching sections to return (1-20).
        doc_type: Optional filter such as 'runbook' or 'api_spec'.
    """
    started = time.perf_counter()
    rag = get_mcp_rag_service()
    with _db_session() as db:
        try:
            chunks, mode = rag.retrieve_chunks(db, query, top_k=top_k, doc_type=doc_type)
            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            log_tool_call(
                db,
                source="mcp",
                tool_name="search_runbooks",
                query_text=query,
                cache_hit=False,
                latency_ms=elapsed_ms,
                status="success",
                metadata={"retrieval_mode": mode, "result_count": len(chunks)},
            )
            return {
                "retrieval_mode": mode,
                "results": [
                    {
                        "document_id": c.document_id,
                        "title": c.title,
                        "source_path": c.source_path,
                        "heading": c.heading,
                        "chunk_index": c.chunk_index,
                        "score": round(c.score, 4),
                        "content": c.content,
                    }
                    for c in chunks
                ],
            }
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            log_tool_call(
                db,
                source="mcp",
                tool_name="search_runbooks",
                query_text=query,
                latency_ms=elapsed_ms,
                status="error",
                error_message=str(exc),
            )
            raise


@mcp.tool()
def ask_runbook(
    question: str,
    top_k: int = 5,
    doc_type: str | None = None,
) -> dict[str, Any]:
    """Ask a question and receive a grounded Claude answer with runbook citations.

    Args:
        question: Engineering or operational question.
        top_k: Number of chunks to retrieve as grounding context.
        doc_type: Optional document type filter.
    """
    started = time.perf_counter()
    rag = get_mcp_rag_service()
    with _db_session() as db:
        try:
            response = rag.answer_query(
                db,
                QueryRequest(question=question, top_k=top_k, doc_type=doc_type),
            )
            log_tool_call(
                db,
                source="mcp",
                tool_name="ask_runbook",
                query_text=question,
                cache_hit=response.cache_hit,
                latency_ms=response.latency_ms,
                status="success",
                metadata={
                    "confidence": response.confidence,
                    "citation_count": len(response.citations),
                },
            )
            return response.model_dump()
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            log_tool_call(
                db,
                source="mcp",
                tool_name="ask_runbook",
                query_text=question,
                latency_ms=elapsed_ms,
                status="error",
                error_message=str(exc),
            )
            raise


@mcp.tool()
def list_runbooks() -> dict[str, Any]:
    """List all engineering runbooks and API specs currently indexed in RunbookMCP."""
    started = time.perf_counter()
    with _db_session() as db:
        docs = db.query(Document).order_by(Document.title.asc()).all()
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        log_tool_call(
            db,
            source="mcp",
            tool_name="list_runbooks",
            latency_ms=elapsed_ms,
            status="success",
            metadata={"document_count": len(docs)},
        )
        return {
            "total": len(docs),
            "documents": [
                {
                    "id": d.id,
                    "title": d.title,
                    "source_path": d.source_path,
                    "doc_type": d.doc_type,
                    "chunk_count": d.chunk_count,
                }
                for d in docs
            ],
        }


@mcp.resource("runbook://docs")
def get_runbook_index() -> str:
    """Return a Markdown catalog of all ingested runbooks."""
    with _db_session() as db:
        docs = db.query(Document).order_by(Document.title.asc()).all()
        if not docs:
            return "# RunbookMCP Catalog\n\nNo documents ingested yet."
        lines = ["# RunbookMCP Catalog", ""]
        for doc in docs:
            lines.append(
                f"- **{doc.title}** (`{doc.doc_type}`) — `{doc.source_path}` "
                f"({doc.chunk_count} chunks, id=`{doc.id}`)"
            )
        return "\n".join(lines)


@mcp.resource("runbook://docs/{document_id}")
def get_runbook_content(document_id: str) -> str:
    """Return the full reconstructed Markdown content of a specific runbook."""
    with _db_session() as db:
        doc = db.query(Document).filter(Document.id == document_id).first()
        if not doc:
            return f"Document '{document_id}' not found."
        chunks = (
            db.query(DocumentChunk)
            .filter(DocumentChunk.document_id == doc.id)
            .order_by(DocumentChunk.chunk_index.asc())
            .all()
        )
        body = "\n\n".join(c.content for c in chunks)
        return f"# {doc.title}\n\nSource: `{doc.source_path}`\n\n{body}"


@mcp.prompt()
def incident_triage(service_name: str, symptoms: str) -> str:
    """Structured incident triage prompt using RunbookMCP tools."""
    return (
        f"You are triaging an incident for **{service_name}**.\n"
        f"Observed symptoms: {symptoms}\n\n"
        "1. Call `search_runbooks` for the service name and key symptom terms.\n"
        "2. Call `ask_runbook` to verify exact mitigation commands, thresholds, and rollback steps.\n"
        "3. Produce a step-by-step triage checklist citing the exact runbook sections."
    )


@mcp.prompt()
def security_review(component: str) -> str:
    """Structured security review prompt grounded in internal engineering specs."""
    return (
        f"Perform a security review for **{component}**.\n\n"
        "1. Use `search_runbooks` to locate authentication, webhook verification, and secret handling rules.\n"
        "2. Verify compliance against documented standards and cite each relevant runbook section."
    )


if __name__ == "__main__":
    init_db()
    mcp.run()
