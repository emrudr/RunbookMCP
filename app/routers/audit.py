"""Audit log inspection endpoint."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import AuditLogEntry, AuditLogListResponse
from app.services.audit import get_recent_logs

router = APIRouter(prefix="/api/v1", tags=["audit"])


@router.get("/audit-logs", response_model=AuditLogListResponse)
def list_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    source: str | None = Query(default=None, pattern="^(api|mcp)$"),
    db: Session = Depends(get_db),
) -> AuditLogListResponse:
    """Return recent REST API and MCP tool call audit logs."""
    logs, total = get_recent_logs(db, limit=limit, source=source)
    return AuditLogListResponse(
        logs=[AuditLogEntry.model_validate(entry) for entry in logs],
        total=total,
    )
