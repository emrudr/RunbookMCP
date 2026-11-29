"""FastAPI application entrypoint for RunbookMCP."""

from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI

from app import __version__
from app.config import get_settings
from app.database import init_db
from app.routers import audit, documents, health, query

settings = get_settings()
logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize database extensions and tables on application startup."""
    init_db()
    yield


app = FastAPI(
    title=settings.app_name,
    description="Engineering Docs & Claude RAG Server with FastMCP integration.",
    version=__version__,
    lifespan=lifespan,
)

app.include_router(health.router)
app.include_router(documents.router)
app.include_router(query.router)
app.include_router(audit.router)
