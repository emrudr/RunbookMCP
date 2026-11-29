"""Seed PostgreSQL + pgvector with all Markdown documents in sample_docs/."""

from pathlib import Path
import sys

# Ensure project root is on sys.path when executed directly
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.database import SessionLocal, init_db  # noqa: E402
from app.routers.documents import ingest_document_record  # noqa: E402
from app.schemas import DocumentIngestRequest  # noqa: E402
from app.services.cache import QueryCache  # noqa: E402
from app.services.embeddings import get_embedding_service  # noqa: E402


def _infer_title(content: str, fallback: str) -> str:
    for line in content.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback.replace("_", " ").title()


def seed_sample_docs(docs_dir: Path | None = None) -> None:
    """Ingest all .md files from sample_docs/ into the database."""
    target_dir = docs_dir or (PROJECT_ROOT / "sample_docs")
    if not target_dir.exists():
        raise FileNotFoundError(f"Sample docs directory not found: {target_dir}")

    init_db()
    embeddings = get_embedding_service()
    cache = QueryCache()

    md_files = sorted(target_dir.glob("*.md"))
    if not md_files:
        print(f"No Markdown files found in {target_dir}")
        return

    with SessionLocal() as db:
        for md_path in md_files:
            content = md_path.read_text(encoding="utf-8")
            title = _infer_title(content, md_path.stem)
            doc_type = "api_spec" if "security" in md_path.stem else "runbook"
            payload = DocumentIngestRequest(
                title=title,
                source_path=f"sample_docs/{md_path.name}",
                content=content,
                doc_type=doc_type,
            )
            result = ingest_document_record(db, payload, embeddings, cache)
            print(
                f"[{result.status.upper()}] {result.document.title} "
                f"({result.chunks_created} chunks)"
            )


if __name__ == "__main__":
    seed_sample_docs()
