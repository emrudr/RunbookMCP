"""PostgreSQL audit logger for REST API queries and MCP tool invocations."""

from typing import Any

from sqlalchemy.orm import Session

from app.models import ToolCallLog


def log_tool_call(
    db: Session,
    *,
    source: str,
    tool_name: str,
    query_text: str | None = None,
    cache_hit: bool = False,
    latency_ms: float = 0.0,
    status: str = "success",
    error_message: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> ToolCallLog:
    """Persist an audit log entry for an API or MCP tool invocation."""
    entry = ToolCallLog(
        source=source,
        tool_name=tool_name,
        query_text=query_text,
        cache_hit=cache_hit,
        latency_ms=round(latency_ms, 2),
        status=status,
        error_message=error_message,
        metadata_json=metadata,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def get_recent_logs(
    db: Session,
    *,
    limit: int = 50,
    source: str | None = None,
) -> tuple[list[ToolCallLog], int]:
    """Return recent audit log entries ordered newest-first, plus total count."""
    query = db.query(ToolCallLog)
    if source:
        query = query.filter(ToolCallLog.source == source)
    total = query.count()
    logs = query.order_by(ToolCallLog.created_at.desc()).limit(limit).all()
    return logs, total
