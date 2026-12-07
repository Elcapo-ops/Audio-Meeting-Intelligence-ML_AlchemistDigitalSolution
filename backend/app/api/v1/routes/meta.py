"""Service metadata endpoint.

Lets the frontend prove end-to-end connectivity through the versioned API prefix
and inspect which queue backend this instance uses. No secrets are exposed -
:meth:`app.core.config.Settings.safe_summary` is the only settings source used.
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.schemas.common import ServiceMeta
from app.workers.queues import describe_queues

router = APIRouter(tags=["system"])


@router.get(
    "/meta",
    response_model=ServiceMeta,
    summary="Service metadata",
    description="Non-sensitive build and queue information for clients and diagnostics.",
)
async def service_meta(request: Request) -> ServiceMeta:
    settings = request.app.state.settings
    return ServiceMeta(
        name=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        api_version="v1",
        queue_backend=settings.queue_backend,
        queues=describe_queues(settings),
    )
