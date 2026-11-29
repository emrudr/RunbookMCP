"""Direct unit tests for FastMCP tools, resources, prompts, and MCP audit logging."""

from app.models import ToolCallLog
from app.routers.documents import ingest_document_record
from app.schemas import DocumentIngestRequest
from app.services.cache import QueryCache
from app.services.rag import RAGService
from mcp_server import server as mcp_mod
from tests.conftest import FakeAnthropicClient, FakeEmbeddingService


def test_mcp_tools_resources_and_prompts(
    db_session_factory,
    monkeypatch,
    fake_claude: FakeAnthropicClient,
):
    fake_embeddings = FakeEmbeddingService()
    fake_cache = QueryCache(redis_url="", ttl_seconds=300)
    rag_service = RAGService(
        anthropic_client=fake_claude,
        embedding_service=fake_embeddings,
        cache=fake_cache,
    )

    monkeypatch.setattr(mcp_mod, "SessionLocal", db_session_factory)
    monkeypatch.setattr(mcp_mod, "_rag_service", rag_service)

    # Seed one runbook directly into the test DB
    with db_session_factory() as db:
        ingested = ingest_document_record(
            db,
            DocumentIngestRequest(
                title="PostgreSQL Failover Runbook",
                source_path="sample_docs/postgres_failover_runbook.md",
                doc_type="runbook",
                content=(
                    "# PostgreSQL Failover Runbook\n\n"
                    "## Manual Replica Promotion\n\n"
                    "Run pg_ctl promote -D /var/lib/postgresql/16/main after pausing PgBouncer."
                ),
            ),
            embedding_service=fake_embeddings,
            cache=fake_cache,
        )
        doc_id = ingested.document.id

    # 1. list_runbooks tool
    listed = mcp_mod.list_runbooks()
    assert listed["total"] == 1
    assert listed["documents"][0]["title"] == "PostgreSQL Failover Runbook"

    # 2. search_runbooks tool
    search_res = mcp_mod.search_runbooks(query="promote replica PgBouncer", top_k=3)
    assert search_res["retrieval_mode"] == "fts"
    assert len(search_res["results"]) == 1
    assert "pg_ctl promote" in search_res["results"][0]["content"]

    # 3. ask_runbook tool
    ask_res = mcp_mod.ask_runbook(question="How do I promote a PostgreSQL replica?")
    assert ask_res["confidence"] == "high"
    assert len(ask_res["citations"]) == 1

    # 4. MCP resources
    catalog_md = mcp_mod.get_runbook_index()
    assert "PostgreSQL Failover Runbook" in catalog_md

    doc_md = mcp_mod.get_runbook_content(doc_id)
    assert "pg_ctl promote" in doc_md

    # 5. MCP prompt templates
    triage_prompt = mcp_mod.incident_triage("payments-db", "primary unreachable")
    assert "payments-db" in triage_prompt
    assert "search_runbooks" in triage_prompt

    sec_prompt = mcp_mod.security_review("webhook-gateway")
    assert "webhook-gateway" in sec_prompt

    # 6. Verify all 3 MCP tool calls were logged to PostgreSQL/SQLite audit table
    with db_session_factory() as db:
        mcp_logs = (
            db.query(ToolCallLog).filter(ToolCallLog.source == "mcp").all()
        )
        assert len(mcp_logs) == 3
        assert {log.tool_name for log in mcp_logs} == {
            "list_runbooks",
            "search_runbooks",
            "ask_runbook",
        }
