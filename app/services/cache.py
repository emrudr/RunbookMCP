"""Redis query cache with SHA-256 keys, TLS (rediss://) support, and in-memory fallback."""

import hashlib
import json
import logging
import threading
import time
from typing import Any

import redis
from redis.exceptions import RedisError

from app.config import get_settings

logger = logging.getLogger(__name__)

_CACHE_PREFIX = "runbookmcp:query:"


class _InMemoryTTLStore:
    """Thread-safe in-memory TTL store used when REDIS_URL is unset."""

    def __init__(self) -> None:
        self._data: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> str | None:
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            value, expires_at = entry
            if time.monotonic() > expires_at:
                del self._data[key]
                return None
            return value

    def set(self, key: str, value: str, ex: int) -> None:
        with self._lock:
            self._data[key] = (value, time.monotonic() + max(1, ex))

    def clear_prefix(self, prefix: str) -> int:
        with self._lock:
            keys = [k for k in self._data if k.startswith(prefix)]
            for k in keys:
                del self._data[k]
            return len(keys)


class QueryCache:
    """Resilient cache supporting redis://, rediss:// (TLS), and in-memory fallback."""

    def __init__(self, redis_url: str | None = None, ttl_seconds: int | None = None) -> None:
        settings = get_settings()
        self.redis_url = (redis_url if redis_url is not None else settings.redis_url).strip()
        self.ttl_seconds = ttl_seconds if ttl_seconds is not None else settings.redis_ttl_seconds
        self._memory = _InMemoryTTLStore()
        self._client: redis.Redis | None = None

        if self.redis_url:
            kwargs: dict[str, Any] = {"decode_responses": True}
            if self.redis_url.startswith("rediss://"):
                kwargs["ssl_cert_reqs"] = None
            self._client = redis.Redis.from_url(self.redis_url, **kwargs)
        else:
            logger.info("REDIS_URL unset; using in-memory query cache fallback.")

    @staticmethod
    def make_cache_key(question: str, top_k: int, doc_type: str | None) -> str:
        """Build a deterministic SHA-256 cache key for a normalized query."""
        normalized = f"{question.strip().lower()}|k={top_k}|type={doc_type or '*'}"
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        return f"{_CACHE_PREFIX}{digest}"

    def get(self, key: str) -> dict[str, Any] | None:
        """Fetch a cached JSON payload, returning None on miss or Redis error."""
        if self._client is None:
            raw = self._memory.get(key)
            return json.loads(raw) if raw is not None else None
        try:
            raw = self._client.get(key)
            if raw is None:
                return None
            return json.loads(raw)
        except RedisError as exc:
            logger.warning("Redis GET failed (degrading to miss): %s", exc)
            return None

    def set(self, key: str, value: dict[str, Any], ttl: int | None = None) -> bool:
        """Store a JSON-serializable payload with TTL."""
        ttl_val = ttl if ttl is not None else self.ttl_seconds
        serialized = json.dumps(value)
        if self._client is None:
            self._memory.set(key, serialized, ex=ttl_val)
            return True
        try:
            self._client.set(key, serialized, ex=ttl_val)
            return True
        except RedisError as exc:
            logger.warning("Redis SET failed: %s", exc)
            return False

    def invalidate_all(self) -> int:
        """Delete all cached query responses (called after document ingest/delete)."""
        if self._client is None:
            return self._memory.clear_prefix(_CACHE_PREFIX)
        try:
            keys = list(self._client.scan_iter(match=f"{_CACHE_PREFIX}*"))
            if not keys:
                return 0
            return int(self._client.delete(*keys))
        except RedisError as exc:
            logger.warning("Redis invalidation failed: %s", exc)
            return 0

    def ping(self) -> bool:
        """Check Redis connectivity (returns True for active in-memory fallback)."""
        if self._client is None:
            return True
        try:
            return bool(self._client.ping())
        except RedisError:
            return False
