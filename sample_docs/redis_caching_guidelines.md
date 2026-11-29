# Redis Caching Guidelines & Incident Mitigation

## Key Naming & TTL Standards
All Redis keys MUST follow the namespace convention `<service>:<entity>:<identifier>` (for example, `runbookmcp:query:<sha256>`).
- Never store unbounded keys without a TTL (`EX`).
- Default cache TTL for read-through queries is `3600` seconds (1 hour).
- Session and rate-limiter keys must use explicit short TTLs (`60`–`900` seconds).

## Memory & Eviction Policy
- Production Redis instances run with `maxmemory-policy allkeys-lru`.
- Alert threshold: **80% memory utilization** triggers a warning in `#platform-alerts`; **90%** pages on-call.
- Never run `KEYS *` in production; always use `SCAN` with `COUNT 100` to avoid blocking the single-threaded event loop.

## Cache Stampede Prevention
For hot keys with expensive database queries:
1. Use jittered TTLs (`base_ttl + random.randint(0, 120)`) to prevent synchronized expiration.
2. Wrap cache-aside reads with graceful degradation: if `RedisError` occurs, log a warning and fall back to PostgreSQL directly rather than failing the user request.

## Cache Invalidation
- On document ingestion, update, or deletion, invalidate `runbookmcp:query:*` keys using `scan_iter` + `delete`.
- If a bad deployment pollutes cache values, flush only the service prefix rather than running `FLUSHALL`.
