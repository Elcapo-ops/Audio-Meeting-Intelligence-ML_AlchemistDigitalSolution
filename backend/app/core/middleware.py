"""Request context middleware.

Assigns a request id (honouring a well-formed inbound ``X-Request-ID``), binds it
to the logging context, echoes it back, and emits one structured log line per
request with status and duration.
"""

from __future__ import annotations

import time
import uuid

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp

from app.core.config import Settings

REQUEST_ID_HEADER = "X-Request-ID"
_MAX_REQUEST_ID_LENGTH = 64
_MIN_REQUEST_ID_LENGTH = 8
_ALLOWED_REQUEST_ID_CHARS = frozenset("-_.")

_log = structlog.get_logger("app.request")


def _clean_request_id(raw: str | None) -> str | None:
    """Accept a client-supplied id only if it is short and header-safe."""
    if not raw:
        return None
    candidate = raw.strip()
    if not _MIN_REQUEST_ID_LENGTH <= len(candidate) <= _MAX_REQUEST_ID_LENGTH:
        return None
    if not all(char.isalnum() or char in _ALLOWED_REQUEST_ID_CHARS for char in candidate):
        return None
    return candidate


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Bind request metadata to logs and propagate the request id."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        super().__init__(app)
        self._settings = settings

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = _clean_request_id(request.headers.get(REQUEST_ID_HEADER)) or uuid.uuid4().hex

        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            http_method=request.method,
            http_path=request.url.path,
        )

        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            _log.exception("request.failed", duration_ms=duration_ms)
            raise

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers[REQUEST_ID_HEADER] = request_id
        _log.info(
            "request.completed",
            status_code=response.status_code,
            duration_ms=duration_ms,
        )
        return response
