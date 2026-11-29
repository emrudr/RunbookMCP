"""Health check endpoint verifying PostgreSQL and Redis connectivity."""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import __version__
from app.database import get_db
from app.schemas import HealthResponse
from app.services.cache import QueryCache

router = APIRouter(tags=["health"])


def get_cache() -> QueryCache:
    """Dependency returning a QueryCache instance."""
    return QueryCache()


@router.get("/health", response_model=HealthResponse)
def health_check(
    db: Session = Depends(get_db),
    cache: QueryCache = Depends(get_cache),
) -> HealthResponse:
    """Return service health status for database and Redis."""
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"

    redis_status = "ok" if cache.ping() else "error"
    overall = "healthy" if db_status == "ok" and redis_status == "ok" else "degraded"

    return HealthResponse(
        status=overall,
        database=db_status,
        redis=redis_status,
        version=__version__,
    )
