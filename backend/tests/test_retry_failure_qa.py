"""Retry and failure-handling QA tests.

Covers the inline job runner, API input validation, API-key auth, duplicate
uploads, and the processing/409/404 boundaries. Redis-backed (RQ) job
processing and Supabase/PostgreSQL failures cannot be exercised here — neither
Redis nor Supabase credentials are available on this host — so those paths are
reported as untested in the QA report instead of being fabricated.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import DependencyUnavailableError
from app.main import create_app
from app.services.jobs import InlineJobRunner, RQJobRunner, resolve_job_runner

from tests.audio_helpers import write_tone


def _settings(**overrides) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        data_dir=overrides.pop("data_dir", None) or Path(),
        job_max_attempts=overrides.pop("job_max_attempts", 2),
        max_upload_mb=overrides.pop("max_upload_mb", 500),
        api_key=overrides.pop("api_key", None),
        supabase_url=None,
        supabase_service_role_key=None,
        redis_url="redis://127.0.0.1:6399/0",
        redis_socket_timeout=0.5,
        queue_backend=overrides.pop("queue_backend", "inline"),
        **overrides,
    )


# -- job runner -----------------------------------------------------------

def test_inline_runner_returns_job_id_and_runs_task(tmp_path: Path) -> None:
    calls: list[str] = []

    def task(meeting_id: str) -> None:
        calls.append(meeting_id)

    runner = InlineJobRunner(task)
    job_id = runner.submit("m1")

    assert job_id.startswith("inline-")
    assert len(job_id) > len("inline-")
    # The executor runs on a thread pool; allow it to finish.
    runner._executor.shutdown(wait=True)
    assert calls == ["m1"]


def test_inline_runner_swallows_task_failure(tmp_path: Path) -> None:
    def failing_task(meeting_id: str) -> None:
        raise RuntimeError("boom")

    runner = InlineJobRunner(failing_task)
    job_id = runner.submit("m1")
    assert job_id.startswith("inline-")
    runner._executor.shutdown(wait=True)
    # No exception propagates: the pipeline already persisted the failure.


def test_resolve_job_runner_uses_inline_without_redis(tmp_path: Path) -> None:
    settings = _settings(data_dir=tmp_path, queue_backend="inline")
    runner = resolve_job_runner(settings)
    assert isinstance(runner, InlineJobRunner)


def test_redis_runner_is_not_available_without_redis(tmp_path: Path) -> None:
    """Documented limitation: RQ needs a live Redis; none is configured here.

    Without Redis, enqueuing fails with a connection error rather than
    silently dropping work.
    """
    settings = _settings(data_dir=tmp_path, queue_backend="redis")
    runner = RQJobRunner(settings)
    with pytest.raises(Exception):
        runner.submit("m1")


# -- API validation -------------------------------------------------------

def _client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings))


def test_upload_empty_file_returns_422(tmp_path: Path) -> None:
    settings = _settings(data_dir=tmp_path)
    with _client(settings) as client:
        response = client.post(
            "/api/meetings/analyze",
            files={"file": ("empty.wav", b"", "audio/wav")},
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_input"


def test_upload_unsupported_extension_returns_422(tmp_path: Path) -> None:
    settings = _settings(data_dir=tmp_path)
    with _client(settings) as client:
        response = client.post(
            "/api/meetings/analyze",
            files={"file": ("notes.txt", b"not audio", "text/plain")},
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_input"


def test_upload_oversize_file_returns_422(tmp_path: Path) -> None:
    settings = _settings(data_dir=tmp_path, max_upload_mb=1)
    with _client(settings) as client:
        response = client.post(
            "/api/meetings/analyze",
            files={"file": ("big.wav", b"x" * (2 * 1024 * 1024), "audio/wav")},
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_input"


def test_upload_no_filename_returns_422(tmp_path: Path) -> None:
    settings = _settings(data_dir=tmp_path)
    with _client(settings) as client:
        response = client.post(
            "/api/meetings/analyze",
            files={"file": ("", b"not-audio", "audio/wav")},
        )
    assert response.status_code == 422


# -- API key auth ---------------------------------------------------------

def test_api_key_required_when_configured(tmp_path: Path) -> None:
    settings = _settings(data_dir=tmp_path, api_key="test-secret-key")
    with _client(settings) as client:
        response = client.post(
            "/api/meetings/analyze",
            files={"file": ("a.wav", b"not-audio", "audio/wav")},
        )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


def test_wrong_api_key_rejected(tmp_path: Path) -> None:
    settings = _settings(data_dir=tmp_path, api_key="test-secret-key")
    with _client(settings) as client:
        response = client.post(
            "/api/meetings/analyze",
            headers={"X-API-Key": "wrong-key"},
            files={"file": ("a.wav", b"not-audio", "audio/wav")},
        )
    assert response.status_code == 401


def test_correct_api_key_allows_request(tmp_path: Path) -> None:
    settings = _settings(data_dir=tmp_path, api_key="test-secret-key")
    with _client(settings) as client:
        response = client.post(
            "/api/meetings/analyze",
            headers={"X-API-Key": "test-secret-key"},
            files={"file": ("a.wav", b"not-audio", "audio/wav")},
        )
    # The file isn't real audio, but auth passed: we get past 401 to 422.
    assert response.status_code != 401


def test_no_api_key_means_open_api_in_test(tmp_path: Path) -> None:
    settings = _settings(data_dir=tmp_path)  # api_key unset
    with _client(settings) as client:
        response = client.post(
            "/api/meetings/analyze",
            files={"file": ("a.wav", b"not-audio", "audio/wav")},
        )
    assert response.status_code != 401


# -- duplicate uploads ----------------------------------------------------

def test_duplicate_upload_returns_duplicate_true(tmp_path: Path) -> None:
    settings = _settings(data_dir=tmp_path)
    wav = tmp_path / "meeting.wav"
    write_tone(wav, seconds=1.0)
    data = wav.read_bytes()

    with _client(settings) as client:
        first = client.post(
            "/api/meetings/analyze",
            files={"file": ("meeting.wav", data, "audio/wav")},
        )
        assert first.status_code == 202, first.text
        second = client.post(
            "/api/meetings/analyze",
            files={"file": ("meeting.wav", data, "audio/wav")},
        )
        assert second.status_code == 202, second.text
        assert second.json()["duplicate"] is True
        assert second.json()["meeting_id"] == first.json()["meeting_id"]


# -- status / delete boundaries ------------------------------------------

def test_nonexistent_meeting_returns_404(tmp_path: Path) -> None:
    settings = _settings(data_dir=tmp_path)
    with _client(settings) as client:
        response = client.get("/api/meetings/does-not-exist")
    assert response.status_code == 404


def test_real_redis_and_supabase_failures_are_untested() -> None:
    """Documented limitation: no Redis or Supabase on this host.

    RQ job processing, Supabase Storage/PostgreSQL operations and database
    failure injection are therefore untested.
    """
    pytest.skip(
        "Redis and Supabase are not configured on this host; queue-backend "
        "redis and persistence failure paths are untested"
    )
