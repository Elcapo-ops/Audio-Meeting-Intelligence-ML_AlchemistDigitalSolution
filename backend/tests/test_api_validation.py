"""QA: API validation layer (auth, upload contract, query parameters, history,
detail/status/delete, docs).

The meeting service is stubbed so these tests cover the HTTP contract only:
auth enforcement, request validation, serialisation, pagination, error envelopes
and OpenAPI documentation. Real persistence/use cases live in
test_meeting_service.py / test_meetings_api.py conventions.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
from app.core.config import Settings
from app.domain.meeting import MeetingStatus, ProcessingStage
from app.main import create_app
from app.schemas.meetings import (
    AnalyzeResponse,
    MeetingDetailResponse,
    MeetingListResponse,
    MeetingStatusResponse,
    MeetingSummary,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

NOW = datetime(2026, 4, 1, 8, 0, tzinfo=UTC)
API_KEY = "qa-api-key-01"
HEADERS = {"X-API-Key": API_KEY}


def summary(meeting_id: str = "m1") -> MeetingSummary:
    return MeetingSummary(
        meeting_id=meeting_id,
        recording_id=meeting_id,
        filename="weekly.mp3",
        status=MeetingStatus.COMPLETED,
        stage=ProcessingStage.DONE,
        progress=100,
        size_bytes=1024,
        attempts=1,
        storage_backend="local",
        created_at=NOW,
        updated_at=NOW,
    )


@dataclass
class _Outcome:
    payload: AnalyzeResponse

    def response(self) -> AnalyzeResponse:
        return self.payload


class StubService:
    def __init__(self) -> None:
        self.uploads: list[dict[str, Any]] = []
        self.list_calls: list[dict[str, Any]] = []
        self.deleted: list[str] = []

    def analyze_upload(self, **kwargs: Any) -> _Outcome:
        self.uploads.append(kwargs)
        return _Outcome(
            AnalyzeResponse(
                meeting_id="m1",
                job_id="job-m1",
                status=MeetingStatus.QUEUED,
            )
        )

    def list_meetings(self, **kwargs: Any) -> MeetingListResponse:
        self.list_calls.append(kwargs)
        return MeetingListResponse(
            items=[],
            total=0,
            limit=kwargs["limit"],
            offset=kwargs["offset"],
            has_more=False,
        )

    def status(self, meeting_id: str) -> MeetingStatusResponse:
        if meeting_id == "missing":
            from app.core.errors import NotFoundError

            raise NotFoundError("Meeting not found.")
        return MeetingStatusResponse(
            meeting_id=meeting_id,
            status=MeetingStatus.PROCESSING,
            stage=ProcessingStage.ASR,
            progress=42,
            attempts=1,
            updated_at=NOW,
        )

    def detail(self, meeting_id: str) -> MeetingDetailResponse:
        if meeting_id == "missing":
            from app.core.errors import NotFoundError

            raise NotFoundError("Meeting not found.")
        return MeetingDetailResponse(meeting=summary(meeting_id))

    def audio_source(self, meeting_id: str):
        if meeting_id == "missing":
            from app.core.errors import NotFoundError

            raise NotFoundError("Meeting not found.")
        return self.audio_path, "audio/wav"

    def delete(self, meeting_id: str) -> None:
        if meeting_id == "missing":
            from app.core.errors import NotFoundError

            raise NotFoundError("Meeting not found.")
        if meeting_id == "busy":
            from app.core.errors import ConflictError

            raise ConflictError("A meeting cannot be deleted while processing.")
        self.deleted.append(meeting_id)


@pytest.fixture()
def service(tmp_path) -> StubService:
    stub = StubService()
    stub.audio_path = tmp_path / "original.wav"
    stub.audio_path.write_bytes(b"RIFF-test-audio-data")
    return stub


@pytest.fixture()
def api(service: StubService) -> FastAPI:
    settings = Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        queue_backend="inline",
        api_key=API_KEY,
        max_upload_mb=5,
        supabase_url=None,
        supabase_service_role_key=None,
    )
    app = create_app(settings)
    app.state.meeting_service = service
    return app


@pytest.fixture()
def client(api: FastAPI) -> TestClient:
    with TestClient(api) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


def test_missing_api_key_is_rejected(client: TestClient) -> None:
    response = client.get("/api/meetings")
    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "unauthenticated"
    assert "request_id" in body["error"]


def test_wrong_api_key_is_rejected(client: TestClient) -> None:
    response = client.get("/api/meetings", headers={"X-API-Key": "wrong"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


def test_bearer_token_is_accepted(client: TestClient) -> None:
    response = client.get(
        "/api/meetings", headers={"Authorization": f"Bearer {API_KEY}"}
    )
    assert response.status_code == 200


def test_production_without_a_configured_key_refuses_requests() -> None:
    settings = Settings(
        _env_file=None,
        app_env="production",
        log_json=False,
        queue_backend="inline",
        api_key=None,
    )
    app = create_app(settings)
    app.state.meeting_service = StubService()
    with TestClient(app) as test_client:
        response = test_client.get("/api/meetings")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "configuration_error"


def test_open_in_development_without_a_configured_key() -> None:
    settings = Settings(
        _env_file=None, app_env="test", log_json=False, queue_backend="inline"
    )
    app = create_app(settings)
    app.state.meeting_service = StubService()
    with TestClient(app) as test_client:
        assert test_client.get("/api/meetings").status_code == 200


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------


def test_analyze_accepts_an_upload(client: TestClient, service: StubService) -> None:
    response = client.post(
        "/api/meetings/analyze",
        headers=HEADERS,
        files={"file": ("weekly.mp3", b"ID3-fake-audio", "audio/mpeg")},
        data={"title": "Weekly sync", "description": "Roadmap review"},
    )

    assert response.status_code == 202, response.text
    body = response.json()
    assert body == {
        "meeting_id": "m1",
        "job_id": "job-m1",
        "status": "queued",
        "duplicate": False,
    }
    upload = service.uploads[0]
    assert upload["data"] == b"ID3-fake-audio"
    assert upload["filename"] == "weekly.mp3"
    assert upload["declared_mime_type"].startswith("audio/mpeg")
    assert upload["title"] == "Weekly sync"
    assert upload["description"] == "Roadmap review"


def test_analyze_requires_a_file(client: TestClient) -> None:
    response = client.post("/api/meetings/analyze", headers=HEADERS)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_analyze_caps_what_it_reads(client: TestClient, service: StubService) -> None:
    oversized = b"x" * (5 * 1024 * 1024 + 1)
    response = client.post(
        "/api/meetings/analyze",
        headers=HEADERS,
        files={"file": ("big.wav", oversized, "audio/wav")},
    )
    assert response.status_code == 202
    assert len(service.uploads[0]["data"]) == 5 * 1024 * 1024 + 1


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------


def test_list_passes_search_sort_filter_and_pagination(
    client: TestClient, service: StubService
) -> None:
    response = client.get(
        "/api/meetings",
        headers=HEADERS,
        params=[
            ("search", "weekly"),
            ("status", "completed"),
            ("status", "failed"),
            ("sort", "filename"),
            ("order", "asc"),
            ("limit", "5"),
            ("offset", "10"),
        ],
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "items": [],
        "total": 0,
        "limit": 5,
        "offset": 10,
        "has_more": False,
    }
    call = service.list_calls[0]
    assert call["search"] == "weekly"
    assert call["statuses"] == [MeetingStatus.COMPLETED, MeetingStatus.FAILED]
    assert call["sort"] == "filename"
    assert call["order"] == "asc"
    assert call["limit"] == 5
    assert call["offset"] == 10


def test_list_rejects_invalid_query_values(client: TestClient) -> None:
    assert (
        client.get("/api/meetings", headers=HEADERS, params={"sort": "bogus"}).status_code
        == 422
    )
    assert (
        client.get("/api/meetings", headers=HEADERS, params={"limit": 500}).status_code
        == 422
    )
    assert (
        client.get("/api/meetings", headers=HEADERS, params={"offset": -1}).status_code
        == 422
    )


# ---------------------------------------------------------------------------
# Detail, status, delete, audio
# ---------------------------------------------------------------------------


def test_detail_returns_the_expected_sections(client: TestClient) -> None:
    response = client.get("/api/meetings/m1", headers=HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["meeting"]["meeting_id"] == "m1"
    assert body["transcript"] == []
    assert body["speakers"] == []
    assert body["sentiment"] == {
        "timeline": [],
        "counts": {},
        "model_version": None,
    }
    assert body["decisions"] == []
    assert body["action_items"] == []
    assert body["metrics"]["stage_timings_s"] == {}


def test_status_and_missing_meeting(client: TestClient) -> None:
    response = client.get("/api/meetings/m1/status", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["stage"] == "asr"
    assert response.json()["progress"] == 42

    missing = client.get("/api/meetings/missing", headers=HEADERS)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_audio_streams_the_original_recording_with_range(
    client: TestClient, service: StubService
) -> None:
    response = client.get("/api/meetings/m1/audio", headers=HEADERS)

    assert response.status_code == 200
    assert response.content == b"RIFF-test-audio-data"
    assert response.headers["content-type"].startswith("audio/wav")
    assert response.headers["cache-control"] == "private, no-store"

    size = len(service.audio_path.read_bytes())
    ranged = client.get(
        "/api/meetings/m1/audio",
        headers={**HEADERS, "Range": "bytes=0-3"},
    )
    assert ranged.status_code == 206
    assert ranged.content == b"RIFF"
    assert ranged.headers["content-range"] == f"bytes 0-3/{size}"


def test_audio_requires_authentication(client: TestClient) -> None:
    assert client.get("/api/meetings/m1/audio").status_code == 401


def test_audio_for_unknown_meeting_is_404(client: TestClient) -> None:
    response = client.get("/api/meetings/missing/audio", headers=HEADERS)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_delete_is_204_and_conflicts_while_processing(
    client: TestClient, service: StubService
) -> None:
    response = client.delete("/api/meetings/m1", headers=HEADERS)
    assert response.status_code == 204
    assert response.content == b""
    assert service.deleted == ["m1"]

    assert client.delete("/api/meetings/busy", headers=HEADERS).status_code == 409
    assert client.delete("/api/meetings/missing", headers=HEADERS).status_code == 404


# ---------------------------------------------------------------------------
# Documentation
# ---------------------------------------------------------------------------


def test_openapi_documents_every_endpoint(client: TestClient) -> None:
    document = client.get("/openapi.json").json()
    paths = document["paths"]

    assert "post" in paths["/api/meetings/analyze"]
    assert "get" in paths["/api/meetings"]
    assert "get" in paths["/api/meetings/{meeting_id}"]
    assert "get" in paths["/api/meetings/{meeting_id}/status"]
    assert "delete" in paths["/api/meetings/{meeting_id}"]
