"""FastAPI application entry point — CORS, lifespan, routers."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.api import classify as classify_router
from app.api import icebergs as icebergs_router
from app.config import get_settings
from app.db import close_client, ensure_indexes, get_client, get_db
from app.logging_config import configure_logging
from app.models import HealthResponse
from app.rate_limit import limiter
from app.services.classifier_service import load_classifier

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("Iceberg Tracker API starting")
    app.state.classifier = load_classifier()

    async def _ensure_indexes_bg():
        try:
            await ensure_indexes(get_db())
        except Exception as exc:
            logger.error("Index setup failed (continuing anyway): %s", exc)

    index_task = asyncio.create_task(_ensure_indexes_bg())
    yield
    index_task.cancel()
    with suppress(asyncio.CancelledError):
        await index_task
    await close_client()
    logger.info("Iceberg Tracker API shutdown complete")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="Iceberg Tracker API",
        version="0.1.0",
        description="Antarctic & North Atlantic iceberg tracking and analytics.",
        lifespan=lifespan,
    )
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(SlowAPIMiddleware)
    app.include_router(icebergs_router.router)
    app.include_router(classify_router.router)

    @app.get("/health", response_model=HealthResponse, tags=["meta"])
    async def health() -> HealthResponse:
        """Liveness for load balancers (Render, etc.) — no external calls."""
        return HealthResponse()

    @app.get("/health/ready", response_model=HealthResponse, tags=["meta"])
    async def health_ready() -> HealthResponse:
        """Optional readiness: verifies MongoDB is reachable."""
        try:
            await asyncio.wait_for(get_client().admin.command("ping"), timeout=3.0)
            return HealthResponse(db="connected")
        except Exception as exc:
            logger.warning("DB readiness check failed: %s", exc)
            return HealthResponse(db="disconnected")

    @app.get("/", tags=["meta"])
    async def root() -> dict[str, str]:
        return {
            "name": "Iceberg Tracker API",
            "docs": "/docs",
            "health": "/health",
        }

    return app


app = create_app()
