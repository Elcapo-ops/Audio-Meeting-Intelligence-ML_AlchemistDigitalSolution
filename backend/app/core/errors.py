"""Centralized error handling.

Domain and transport code raise :class:`AppError` subclasses. Handlers registered
here translate them (and framework errors) into one envelope shape:

    {"error": {"code": "...", "message": "...", "details": ..., "request_id": "..."}}

Unexpected exceptions are logged with a stack trace and never leak internals to
the client unless ``DEBUG=true``.
"""

from __future__ import annotations

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import Settings
from app.schemas.common import ErrorDetail, ErrorEnvelope

_log = structlog.get_logger("app.errors")


class AppError(Exception):
    """Base class for expected, client-safe failures."""

    status_code: int = 500
    code: str = "internal_error"
    message: str = "An unexpected error occurred."

    def __init__(
        self,
        message: str | None = None,
        *,
        details: object | None = None,
        status_code: int | None = None,
        code: str | None = None,
    ) -> None:
        self.message = message or type(self).message
        self.details = details
        if status_code is not None:
            self.status_code = status_code
        if code is not None:
            self.code = code
        super().__init__(self.message)


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"
    message = "The requested resource does not exist."


class ConflictError(AppError):
    status_code = 409
    code = "conflict"
    message = "The request conflicts with the current state of the resource."


class InvalidInputError(AppError):
    status_code = 422
    code = "invalid_input"
    message = "The submitted values are not acceptable."


class AuthenticationError(AppError):
    status_code = 401
    code = "unauthenticated"
    message = "Authentication is required."


class PermissionDeniedError(AppError):
    status_code = 403
    code = "forbidden"
    message = "You do not have access to this resource."


class DependencyUnavailableError(AppError):
    status_code = 503
    code = "dependency_unavailable"
    message = "A required dependency is not available."


class ConfigurationError(AppError):
    status_code = 500
    code = "configuration_error"
    message = "The service is misconfigured."


def _current_request_id() -> str | None:
    return structlog.contextvars.get_contextvars().get("request_id")


def _error_response(
    status_code: int,
    code: str,
    message: str,
    details: object | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    envelope = ErrorEnvelope(
        error=ErrorDetail(
            code=code,
            message=message,
            details=details,
            request_id=_current_request_id(),
        )
    )
    return JSONResponse(
        status_code=status_code,
        content=envelope.model_dump(mode="json"),
        headers=headers,
    )


def register_exception_handlers(app: FastAPI, settings: Settings) -> None:
    """Attach handlers for app, validation, HTTP and unexpected errors."""

    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        log = _log.warning if exc.status_code < 500 else _log.error
        log(
            "request.app_error",
            code=exc.code,
            status_code=exc.status_code,
            message=exc.message,
            details=exc.details,
        )
        return _error_response(exc.status_code, exc.code, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        details = [
            {
                "loc": list(error.get("loc", [])),
                "msg": error.get("msg"),
                "type": error.get("type"),
            }
            for error in exc.errors()
        ]
        _log.info("request.validation_failed", errors=len(details))
        return _error_response(
            422,
            "invalid_request",
            "Request validation failed.",
            details,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_error(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        message = exc.detail if isinstance(exc.detail, str) else "HTTP error."
        return _error_response(
            exc.status_code,
            f"http_{exc.status_code}",
            message,
            headers=dict(exc.headers or {}),
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        _log.exception("request.unhandled_error", error_type=type(exc).__name__)
        details = {"type": type(exc).__name__} if settings.debug else None
        return _error_response(
            500,
            "internal_error",
            "An unexpected error occurred.",
            details,
        )
