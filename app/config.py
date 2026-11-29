"""Application configuration loaded from environment variables via pydantic-settings."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized configuration for RunbookMCP."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_name: str = "RunbookMCP"
    app_env: str = "development"
    log_level: str = "INFO"

    # PostgreSQL + pgvector
    database_url: str = "postgresql+psycopg2://runbook:runbook@localhost:5432/runbookmcp"

    # Redis (leave empty for automatic in-memory cache fallback)
    redis_url: str = ""
    redis_ttl_seconds: int = 3600

    # Anthropic Claude API
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-20250514"

    # Embeddings & Chunking
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    chunk_size: int = 800
    chunk_overlap: int = 120

    # Retrieval
    top_k_results: int = 5
    similarity_threshold: float = 0.35


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
