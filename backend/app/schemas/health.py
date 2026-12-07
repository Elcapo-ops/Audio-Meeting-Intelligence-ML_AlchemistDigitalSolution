"""Health-check DTOs."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ComponentState = Literal["ok", "degraded", "error", "disabled", "unknown"]


class ComponentStatus(BaseModel):
    """Result of probing one external dependency."""

    name: str = Field(examples=["redis"])
    status: ComponentState
    detail: str | None = None
    latency_ms: float | None = Field(default=None, ge=0)


class LivenessResponse(BaseModel):
    """Returned by ``/healthz``: the process is up and serving HTTP."""

    status: Literal["ok"] = "ok"
    service: str
    version: str
    environment: str
    uptime_s: float = Field(ge=0)


class ReadinessResponse(BaseModel):
    """Returned by ``/readyz``: dependencies required to accept work are usable."""

    status: Literal["ready", "not_ready"]
    components: list[ComponentStatus]
    checked_at: datetime
