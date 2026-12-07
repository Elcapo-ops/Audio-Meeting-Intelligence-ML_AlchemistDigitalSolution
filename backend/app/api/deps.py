"""Shared FastAPI dependencies (authentication + service access).

Authentication model: one service API key, sent as ``X-API-Key`` (``Authorization:
Bearer`` is accepted too). It is configured with ``SAMCI_API_KEY``.

* Key configured  -> every request must present it (constant-time comparison).
* No key, development/test -> the API is open, so local work needs no setup.
* No key, production -> requests are refused (500 configuration_error) rather
  than silently exposing uploaded meeting audio and transcripts.
"""

from __future__ import annotations

import hmac

from fastapi import Request

from app.core.config import Settings
from app.core.errors import AuthenticationError, ConfigurationError
from app.services.meetings import MeetingService

API_KEY_HEADER = "X-API-Key"


def _presented_key(request: Request) -> str | None:
    header = request.headers.get(API_KEY_HEADER)
    if header and header.strip():
        return header.strip()
    authorization = request.headers.get("Authorization", "")
    scheme, _, value = authorization.partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    return None


def require_api_key(request: Request) -> None:
    """Reject requests that do not carry the configured service key."""
    settings: Settings = request.app.state.settings
    configured = (settings.api_key or "").strip()

    if not configured:
        if settings.is_production:
            raise ConfigurationError(
                "SAMCI_API_KEY must be set when APP_ENV=production.",
                details={"header": API_KEY_HEADER},
            )
        return

    presented = _presented_key(request)
    if presented is None or not hmac.compare_digest(presented, configured):
        raise AuthenticationError(
            "A valid API key is required.",
            details={"header": API_KEY_HEADER},
        )


def get_meeting_service(request: Request) -> MeetingService:
    """Return the process-wide meeting service built by the app factory."""
    service = getattr(request.app.state, "meeting_service", None)
    if service is None:  # pragma: no cover - defensive, create_app always sets it
        raise ConfigurationError("The meetings service is not configured.")
    return service
