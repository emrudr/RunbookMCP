"""Shared pytest fixtures for 100% offline testing (SQLite, mocked Claude & FastEmbed)."""

from collections.abc import Generator
import os
from types import SimpleNamespace

# Force offline SQLite before importing app modules so lifespan never touches Postgres
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["REDIS_URL"] = ""

from fastapi.testclient import TestClient  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.main as main_mod  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import documents as documents_router  # noqa: E402
from app.routers import health as health_router  # noqa: E402
from app.routers import query as query_router  # noqa: E402
from app.services.cache import QueryCache  # noqa: E402
from app.services.embeddings import get_embedding_service  # noqa: E402
from app.services.rag import RAGService  # noqa: E402


class FakeEmbeddingService:
    """Deterministic 384-dim embedding stub (avoids ONNX model download in tests)."""

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[0.05] * 384 for _ in texts]

    def embed_query(self, query: str) -> list[float]:
        return [0.05] * 384


class FakeAnthropicMessages:
    """Mock for anthropic.Anthropic().messages."""

    def __init__(self) -> None:
        self.call_count = 0

    def create(self, **kwargs):
        self.call_count += 1
        return SimpleNamespace(
            content=[
                SimpleNamespace(
                    type="tool_use",
                    name="submit_rag_answer",
                    input={
                        "answer": (
                            "Verify the X-Webhook-Signature header using HMAC-SHA256 "
                            "over the raw request body and a 300-second replay window [Source 1]."
                        ),
                        "cited_source_numbers": [1],
                        "confidence": "high",
                    },
                )
            ]
        )


class FakeAnthropicClient:
    """Drop-in offline replacement for anthropic.Anthropic."""

    def __init__(self) -> None:
        self.messages = FakeAnthropicMessages()


@pytest.fixture()
def db_session_factory():
    """Create a fresh in-memory SQLite engine & sessionmaker per test."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    yield TestingSessionLocal
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture()
def db_session(db_session_factory) -> Generator[Session, None, None]:
    """Yield a SQLAlchemy session backed by in-memory SQLite."""
    db = db_session_factory()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture()
def fake_claude() -> FakeAnthropicClient:
    """Return a mocked Anthropic client."""
    return FakeAnthropicClient()


@pytest.fixture()
def fake_cache() -> QueryCache:
    """Return an in-memory QueryCache (no Redis server required)."""
    return QueryCache(redis_url="", ttl_seconds=300)


@pytest.fixture()
def client(
    db_session_factory,
    fake_claude: FakeAnthropicClient,
    fake_cache: QueryCache,
    monkeypatch,
) -> Generator[TestClient, None, None]:
    """FastAPI TestClient with offline DB, cache, embeddings, and Claude mocks."""
    monkeypatch.setattr(main_mod, "init_db", lambda: None)
    fake_embeddings = FakeEmbeddingService()
    rag_service = RAGService(
        anthropic_client=fake_claude,
        embedding_service=fake_embeddings,
        cache=fake_cache,
    )

    def _override_get_db():
        db = db_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_embedding_service] = lambda: fake_embeddings
    app.dependency_overrides[query_router.get_rag_service] = lambda: rag_service
    app.dependency_overrides[health_router.get_cache] = lambda: fake_cache
    app.dependency_overrides[documents_router.get_cache] = lambda: fake_cache

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
