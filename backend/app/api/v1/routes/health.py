"""Liveness and readiness probes.

``/healthz`` answers "is this process alive?" and must never touch a dependency.
``/readyz`` answers "can this process accept work?" and probes Redis when the
queue backend is enabled. Readiness returns 503 (not an error envelope) so a
probe can read the component breakdown that explains the failure.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime

from fastapi import APIRouter, Request, Response, status

from app.schemas.health import ComponentStatus, LivenessResponse, ReadinessResponse

router = APIRouter(tags=["system"])


def _ping_database(database_url: str) -> None:
    """Open one short-lived connection and run a trivial query."""
    import psycopg

    with psycopg.connect(
        database_url, connect_timeout=5, prepare_threshold=None
    ) as connection:
        connection.execute("SELECT 1")


async def _database_status(database_url: str) -> ComponentStatus:
    started = time.perf_counter()
    try:
        await asyncio.to_thread(_ping_database, database_url)
    except Exception as exc:  # connection refused, auth failure, DNS, ...
        return ComponentStatus(
            name="database",
            status="error",
            detail=f"{type(exc).__name__}: {exc}"[:200],
        )
    latency_ms = round((time.perf_counter() - started) * 1000, 2)
    return ComponentStatus(
        name="database", status="ok", detail="SELECT 1 ok", latency_ms=latency_ms
    )


def _uptime_seconds(request: Request) -> float:
    started_at = getattr(request.app.state, "started_at", None)
    if started_at is None:
        return 0.0
    return round(max(0.0, time.monotonic() - started_at), 3)


@router.get(
    "/healthz",
    response_model=LivenessResponse,
    summary="Liveness probe",
    description="Returns 200 while the process is running. Does not check dependencies.",
)
async def liveness(request: Request) -> LivenessResponse:
    settings = request.app.state.settings
    return LivenessResponse(
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        uptime_s=_uptime_seconds(request),
    )


@router.get(
    "/readyz",
    response_model=ReadinessResponse,
    summary="Readiness probe",
    description=(
        "Returns 200 when dependencies required to accept work are usable, "
        "503 with the failing components otherwise."
    ),
    responses={503: {"model": ReadinessResponse, "description": "One or more dependencies failed"}},
)
async def readiness(request: Request, response: Response) -> ReadinessResponse:
    settings = request.app.state.settings
    components: list[ComponentStatus] = []

    redis_health = getattr(request.app.state, "redis", None)
    if settings.queue_backend == "redis" and redis_health is not None:
        components.append(await redis_health.check())
    else:
        components.append(
            ComponentStatus(
                name="redis",
                status="disabled",
                detail="QUEUE_BACKEND=inline: background jobs are not available.",
            )
        )

    database_url = (settings.database_url or "").strip()
    if database_url:
        components.append(await _database_status(database_url))

    ready = all(component.status in {"ok", "disabled"} for component in components)
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return ReadinessResponse(
        status="ready" if ready else "not_ready",
        components=components,
        checked_at=datetime.now(UTC),
    )
