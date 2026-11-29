"""Lightweight local embeddings using FastEmbed (ONNX BAAI/bge-small-en-v1.5)."""

from functools import lru_cache
import logging
from typing import TYPE_CHECKING

from app.config import get_settings

if TYPE_CHECKING:
    from fastembed import TextEmbedding

logger = logging.getLogger(__name__)


class EmbeddingService:
    """Lazy-loading wrapper around FastEmbed for 384-dimensional embeddings."""

    def __init__(self, model_name: str | None = None) -> None:
        settings = get_settings()
        self.model_name = model_name or settings.embedding_model
        self._model: TextEmbedding | None = None

    def _get_model(self) -> "TextEmbedding":
        if self._model is None:
            from fastembed import TextEmbedding

            logger.info("Loading FastEmbed model: %s", self.model_name)
            self._model = TextEmbedding(model_name=self.model_name)
        return self._model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Generate 384-dim embeddings for a batch of document chunks."""
        if not texts:
            return []
        model = self._get_model()
        return [vec.tolist() for vec in model.embed(texts)]

    def embed_query(self, query: str) -> list[float]:
        """Generate a 384-dim embedding for a single search query."""
        vectors = self.embed_texts([query])
        return vectors[0] if vectors else []


@lru_cache
def get_embedding_service() -> EmbeddingService:
    """Return a cached singleton EmbeddingService."""
    return EmbeddingService()
