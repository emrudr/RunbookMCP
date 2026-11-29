# RunbookMCP — Engineering Docs & Claude RAG Server

A lightweight, production-ready Python backend and **Model Context Protocol (MCP)** server that ingests internal engineering runbooks and API specs, serves grounded RAG answers with source citations via the **Anthropic Claude API**, caches queries in **Redis**, logs every API and MCP tool call to **PostgreSQL**, and exposes tools, resources, and prompt templates directly to **Claude Code** and **Claude Desktop** via **FastMCP**.

Designed to run smoothly on **macOS** and **1–2 GB RAM AWS EC2** instances (no LangChain, LlamaIndex, PyTorch, or sentence-transformers).

---

## Architecture

```text
┌─────────────────────────┐       ┌──────────────────────────────────┐
│  Claude Desktop / Code  │◄─MCP─►│  mcp_server/server.py (FastMCP)  │
└─────────────────────────┘       └───────────────┬──────────────────┘
                                                  │
┌─────────────────────────┐       ┌───────────────▼──────────────────┐
│   HTTP Clients / curl   │◄─REST─►│     app/main.py (FastAPI)        │
└─────────────────────────┘       └───────┬───────────────┬──────────┘
                                          │               │
                          ┌───────────────▼──┐         ┌──▼────────────────┐
                          │   Redis 7 Cache  │         │  RAGService       │
                          │  (SHA-256 + TTL) │         │  - FastEmbed ONNX │
                          └──────────────────┘         │  - pgvector + FTS │
                                                       │  - Anthropic SDK  │
                                                       └─────────┬─────────┘
                                                                 │
                                                       ┌─────────▼─────────┐
                                                       │ PostgreSQL 16     │
                                                       │ + pgvector (384d) │
                                                       │ + tool_call_logs  │
                                                       └───────────────────┘
```

---

## Key Features

- **Heading-Aware Markdown Chunker** (`app/services/chunker.py`): Splits runbooks along `#`–`####` headings with breadcrumb context and configurable overlap.
- **Lightweight Local Embeddings** (`app/services/embeddings.py`): Uses `fastembed` (`BAAI/bge-small-en-v1.5`, 384-dim ONNX) — ~10x lighter than PyTorch.
- **pgvector + PostgreSQL FTS Fallback** (`app/services/rag.py`): Cosine similarity search in `pgvector`, automatically falling back to PostgreSQL `tsvector` full-text search if needed.
- **Grounded Claude Citations**: Uses the official `anthropic` SDK with structured tool output (`submit_rag_answer`) so every answer includes verified `Citation` objects and confidence levels.
- **Redis Query Cache** (`app/services/cache.py`): Caches normalized queries under SHA-256 keys with automatic invalidation on document ingest/delete, degrading gracefully if Redis is unavailable.
- **PostgreSQL Audit Trail** (`app/services/audit.py`): Records every REST API query and MCP tool invocation (`source`, `tool_name`, `cache_hit`, `latency_ms`, `status`).
- **FastMCP Server** (`mcp_server/server.py`): Exposes `search_runbooks`, `ask_runbook`, `list_runbooks`, `runbook://docs` resources, and `incident_triage` / `security_review` prompt templates.

---

## Local Quickstart (venv + Supabase / Neon or Local Postgres)

Run RunbookMCP locally without Docker using a Python virtual environment:

1. **Create and activate a virtual environment:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure `.env`:**
   ```bash
   cp .env.example .env
   ```
   - Set `ANTHROPIC_API_KEY=sk-ant-...`
   - Set `DATABASE_URL` to your local PostgreSQL (`postgresql+psycopg2://runbook:runbook@localhost:5432/runbookmcp`) or an SSL-enabled cloud Postgres URL (e.g., **Supabase** or **Neon** with `?sslmode=require`).
   - Leave `REDIS_URL` empty to use the built-in thread-safe **in-memory cache fallback**, or point it to a `redis://` or TLS `rediss://` (e.g., Upstash) URL.

3. **Seed sample runbooks & start the API:**
   ```bash
   python scripts/seed_docs.py
   uvicorn app.main:app --reload --port 8000
   ```

---

## Docker / AWS EC2 Deployment

1. **Configure environment:**
   ```bash
   cp .env.example .env
   # Edit .env and set ANTHROPIC_API_KEY=sk-ant-...
   ```

2. **Start PostgreSQL (`pgvector`), Redis, and FastAPI:**
   ```bash
   docker compose up -d --build
   ```

3. **Seed the 4 sample engineering runbooks:**
   ```bash
   docker compose exec api python scripts/seed_docs.py
   ```

4. **Verify health & query:**
   ```bash
   curl -s http://localhost:8000/health | jq
   curl -s -X POST http://localhost:8000/api/v1/query \
     -H "Content-Type: application/json" \
     -d '{"question": "How do we verify payment webhook signatures?"}' | jq
   ```

---

## Connecting to Claude Desktop & Claude Code

1. Create a local virtual environment and install dependencies:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. Update `configs/claude_desktop_config.json` with your absolute path and `ANTHROPIC_API_KEY`, then copy it to:
   - **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
3. For **Claude Code**, register the MCP server:
   ```bash
   claude mcp add runbookmcp -- /ABS/PATH/TO/.venv/bin/python -m mcp_server.server
   ```

---

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | PostgreSQL and Redis connectivity check |
| `POST` | `/api/v1/documents/ingest` | Chunk, embed, and upsert a Markdown runbook |
| `GET` | `/api/v1/documents` | List all ingested documents |
| `DELETE` | `/api/v1/documents/{document_id}` | Delete a document and invalidate cache |
| `POST` | `/api/v1/query` | Cached RAG query with Claude citations |
| `GET` | `/api/v1/audit-logs` | Inspect recent API and MCP tool call logs |

---

## Running Tests & Linting (100% Offline)

```bash
ruff check app mcp_server scripts tests
pytest -v
```
