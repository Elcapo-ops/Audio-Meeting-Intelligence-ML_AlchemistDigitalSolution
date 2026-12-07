"""Health, readiness, CORS and metadata behaviour."""

from __future__ import annotations

from app.core.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient


def test_liveness_reports_ok(client: TestClient) -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"]
    assert body["version"] == "0.1.0"
    assert body["environment"] == "test"
    assert body["uptime_s"] >= 0


def test_request_id_is_echoed_when_well_formed(client: TestClient) -> None:
    response = client.get("/healthz", headers={"X-Request-ID": "req-abc-12345"})

    assert response.headers["X-Request-ID"] == "req-abc-12345"


def test_request_id_is_replaced_when_malformed(client: TestClient) -> None:
    response = client.get("/healthz", headers={"X-Request-ID": "bad id with spaces!"})

    generated = response.headers["X-Request-ID"]
    assert generated != "bad id with spaces!"
    assert len(generated) == 32  # uuid4 hex


def test_readiness_reports_redis_disabled_for_inline_backend(client: TestClient) -> None:
    response = client.get("/readyz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["components"] == [
        {
            "name": "redis",
            "status": "disabled",
            "detail": "QUEUE_BACKEND=inline: background jobs are not available.",
            "latency_ms": None,
        }
    ]
    assert body["checked_at"]


def test_readiness_returns_503_when_redis_is_unreachable(app_settings: Settings) -> None:
    settings = app_settings.model_copy(
        update={
            "queue_backend": "redis",
            "redis_url": "redis://127.0.0.1:6399/0",
            "redis_socket_timeout": 0.5,
        }
    )
    app = create_app(settings)

    with TestClient(app) as client:
        response = client.get("/readyz")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["components"][0]["name"] == "redis"
    assert body["components"][0]["status"] == "error"
    assert body["components"][0]["detail"]


def test_cors_allows_configured_origin(client: TestClient) -> None:
    response = client.options(
        "/healthz",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_cors_rejects_unknown_origin(client: TestClient) -> None:
    response = client.options(
        "/healthz",
        headers={
            "Origin": "http://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert "access-control-allow-origin" not in response.headers


def test_meta_describes_service_and_queues(client: TestClient) -> None:
    response = client.get("/api/v1/meta")

    assert response.status_code == 200
    body = response.json()
    assert body["api_version"] == "v1"
    assert body["queue_backend"] == "inline"
    assert body["queues"] == ["samci:pipeline", "samci:asr", "samci:diarize", "samci:nlp"]
    assert "supabase_service_role_key" not in body


def test_root_redirects_to_docs(client: TestClient) -> None:
    response = client.get("/", follow_redirects=False)

    assert response.status_code in {302, 307}
    assert response.headers["location"] == "/docs"
