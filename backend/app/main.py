"""Application factory and ASGI entrypoint.

Run from ``backend/``::

    uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

Routers stay thin: they validate, delegate to services and return DTOs. ML
inference is never imported here.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from app.api.v1.router import api_router
from app.api.v1.routes.health import router as health_router
from app.api.v1.routes.meetings import router as meetings_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import REQUEST_ID_HEADER, RequestContextMiddleware
from app.core.redis import RedisHealth
from app.services.meetings import build_meeting_service

_log = structlog.get_logger("app.lifecycle")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI application.

    Accepting ``settings`` keeps the app testable: tests construct an app with a
    deterministic configuration instead of mutating the environment.
    """
    settings = settings or get_settings()
    configure_logging(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.started_at = time.monotonic()
        app.state.redis = RedisHealth(settings) if settings.queue_backend == "redis" else None
        _log.info(
            "app.started",
            service=settings.app_name,
            version=settings.app_version,
            app_env=settings.app_env,
            queue_backend=settings.queue_backend,
        )
        try:
            yield
        finally:
            if app.state.redis is not None:
                await app.state.redis.aclose()
            _log.info("app.stopped")

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        summary="Meeting audio -> transcript, speakers, insights and minutes of meeting.",
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
        lifespan=lifespan,
        openapi_tags=[
            {
                "name": "meetings",
                "description": (
                    "Upload, track, inspect and delete meeting recordings. "
                    "Processing runs asynchronously in a worker."
                ),
            },
            {
                "name": "system",
                "description": "Health probes and non-sensitive service metadata.",
            },
        ],
    )
    app.state.settings = settings
    app.state.started_at = time.monotonic()
    # Built once per process; models load lazily inside the worker, never here.
    app.state.meeting_service = build_meeting_service(settings)

    # Middleware runs in reverse registration order: the last one added is the
    # outermost. CORS must be outermost so error responses also carry headers.
    app.add_middleware(RequestContextMiddleware, settings=settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Accept",
            "X-API-Key",
            REQUEST_ID_HEADER,
        ],
        expose_headers=[REQUEST_ID_HEADER],
        max_age=600,
    )

    register_exception_handlers(app, settings)

    # Probes live at the root: orchestrators and the frontend expect /healthz.
    app.include_router(health_router)
    # The meetings contract is /api/meetings (see docs/meetings-api.md);
    # system endpoints keep the versioned prefix.
    app.include_router(meetings_router, prefix=settings.meetings_api_prefix)
    app.include_router(api_router, prefix=settings.api_v1_prefix)

    @app.get("/", include_in_schema=False)
    async def _root(request: Request) -> RedirectResponse:
        target = "/docs" if not settings.is_production else "/healthz"
        return RedirectResponse(url=target)

    return app


app = create_app()
