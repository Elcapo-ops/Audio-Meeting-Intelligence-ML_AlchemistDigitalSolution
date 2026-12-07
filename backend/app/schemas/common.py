"""Shared DTOs used across the API surface."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    """Machine-readable error payload.

    ``code`` is stable and safe to branch on in the frontend; ``message`` is for
    humans. ``request_id`` matches the ``X-Request-ID`` response header and the
    structured log line for the same request.
    """

    code: str = Field(examples=["not_found"])
    message: str = Field(examples=["Meeting not found."])
    details: Any | None = None
    request_id: str | None = None


class ErrorEnvelope(BaseModel):
    """Every non-2xx response from this API uses this envelope."""

    error: ErrorDetail


class ServiceMeta(BaseModel):
    """Non-sensitive service description used by clients to confirm connectivity."""

    name: str
    version: str
    environment: str
    api_version: str
    queue_backend: str
    queues: list[str]
