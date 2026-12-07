"""Centralized error handling: one envelope shape for every failure."""

from __future__ import annotations

from app.core.config import Settings
from app.core.errors import AppError, DependencyUnavailableError, NotFoundError
from app.main import create_app
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field


class _Payload(BaseModel):
    name: str = Field(min_length=3)


def test_unknown_route_returns_error_envelope(client: TestClient) -> None:
    response = client.get("/does-not-exist")

    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "http_404"
    assert body["error"]["message"]
    assert body["error"]["request_id"]
    assert response.headers["X-Request-ID"] == body["error"]["request_id"]


def test_app_error_maps_status_code_and_details(app_settings: Settings) -> None:
    app = create_app(app_settings)

    @app.get("/_test/boom")
    async def boom() -> None:
        raise NotFoundError("Meeting not found.", details={"meeting_id": "abc"})

    with TestClient(app) as client:
        response = client.get("/_test/boom")

    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "not_found"
    assert body["error"]["message"] == "Meeting not found."
    assert body["error"]["details"] == {"meeting_id": "abc"}


def test_unknown_app_error_defaults_to_500() -> None:
    error = AppError()

    assert error.status_code == 500
    assert error.code == "internal_error"
    assert error.message


def test_dependency_error_is_503(app_settings: Settings) -> None:
    app = create_app(app_settings)

    @app.get("/_test/unavailable")
    async def unavailable() -> None:
        raise DependencyUnavailableError("Redis is not reachable.")

    with TestClient(app) as client:
        response = client.get("/_test/unavailable")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "dependency_unavailable"


def test_validation_error_uses_envelope_namespace(app_settings: Settings) -> None:
    app = create_app(app_settings)

    @app.post("/_test/echo")
    async def echo(payload: _Payload) -> dict[str, str]:
        return {"name": payload.name}

    with TestClient(app) as client:
        response = client.post("/_test/echo", json={"name": "x"})

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "invalid_request"
    assert isinstance(body["error"]["details"], list)
    assert body["error"]["details"][0]["loc"] == ["body", "name"]
    assert body["error"]["request_id"]


def test_valid_payload_still_succeeds(app_settings: Settings) -> None:
    app = create_app(app_settings)

    @app.post("/_test/echo")
    async def echo(payload: _Payload) -> dict[str, str]:
        return {"name": payload.name}

    with TestClient(app) as client:
        response = client.post("/_test/echo", json={"name": "valid"})

    assert response.status_code == 200
    assert response.json() == {"name": "valid"}
