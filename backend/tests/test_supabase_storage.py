"""Supabase Storage adapter tests (httpx MockTransport, no network)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from app.core.config import Settings
from app.core.errors import ConfigurationError
from app.storage.supabase_storage import (
    AudioStorageError,
    SupabaseAudioStorage,
    resolve_audio_storage,
)

URL = "https://project.supabase.co"
KEY = "service-role-key"


def adapter(handler, bucket: str = "meeting-audio") -> SupabaseAudioStorage:
    return SupabaseAudioStorage(
        supabase_url=URL,
        service_role_key=KEY,
        bucket=bucket,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_upload_posts_the_object_with_service_headers(tmp_path: Path) -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return httpx.Response(200, json={"Key": "meeting-audio/m1/original.mp3"})

    audio = tmp_path / "original.mp3"
    audio.write_bytes(b"fake-mp3")

    result = adapter(handler).upload(audio, "m1/original.mp3")

    request = captured["request"]
    assert result == "m1/original.mp3"
    assert request.method == "POST"
    assert request.url.path == "/storage/v1/object/meeting-audio/m1/original.mp3"
    assert request.headers["apikey"] == KEY
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert request.headers["x-upsert"] == "true"
    assert request.headers["Content-Type"] == "audio/mpeg"
    assert request.content == b"fake-mp3"
    assert KEY not in request.content.decode("utf-8")


def test_upload_rejects_provider_errors(tmp_path: Path) -> None:
    audio = tmp_path / "original.wav"
    audio.write_bytes(b"wav")

    with pytest.raises(AudioStorageError, match="HTTP 403"):
        adapter(lambda request: httpx.Response(403, text="denied")).upload(
            audio, "m1/original.wav"
        )


def test_delete_is_idempotent_for_missing_objects() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(404, text="not found")

    assert adapter(handler).delete("m1/original.mp3") is False
    assert seen[0].method == "DELETE"
    assert seen[0].url.path == "/storage/v1/object/meeting-audio/m1/original.mp3"


def test_delete_reports_provider_errors() -> None:
    with pytest.raises(AudioStorageError, match="HTTP 500"):
        adapter(lambda request: httpx.Response(500, text="boom")).delete(
            "m1/original.mp3"
        )


def test_object_keys_cannot_escape_the_bucket() -> None:
    with pytest.raises(ValueError):
        SupabaseAudioStorage.object_key("../etc", ".mp3")
    assert SupabaseAudioStorage.object_key("m1", "mp3") == "m1/original.mp3"


def test_resolve_audio_storage_needs_both_credentials(tmp_path: Path) -> None:
    local_only = Settings(
        _env_file=None, app_env="test", data_dir=tmp_path, supabase_url=None,
        supabase_service_role_key=None,
    )
    assert resolve_audio_storage(local_only) is None

    configured = Settings(
        _env_file=None,
        app_env="test",
        data_dir=tmp_path,
        supabase_url=URL,
        supabase_service_role_key=KEY,
    )
    assert isinstance(resolve_audio_storage(configured), SupabaseAudioStorage)

    half = Settings(
        _env_file=None,
        app_env="test",
        data_dir=tmp_path,
        supabase_url=URL,
        supabase_service_role_key=None,
    )
    with pytest.raises(ConfigurationError, match="SAMCI_SUPABASE_SERVICE_ROLE_KEY"):
        resolve_audio_storage(half)


def test_meeting_service_uses_supabase_storage_when_configured(tmp_path: Path) -> None:
    """The factory wires the adapter into uploads/deletes, not just settings."""
    from app.services.meetings import MeetingService

    settings = Settings(
        _env_file=None,
        app_env="test",
        data_dir=tmp_path,
        supabase_url=URL,
        supabase_service_role_key=KEY,
    )

    service = MeetingService.from_settings(settings)

    assert service._storage is not None  # noqa: SLF001 - wiring assertion
    assert service._storage.endpoint == f"{URL}/storage/v1/object/meeting-audio"


def test_upload_body_is_not_json_encoded(tmp_path: Path) -> None:
    """The object bytes go as-is; only the URL carries the key."""
    audio = tmp_path / "original.m4a"
    audio.write_bytes(b"\x00\x01binary")
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return httpx.Response(200, text="{}")

    adapter(handler).upload(audio, "m1/original.m4a")
    request = captured["request"]
    assert json.dumps(KEY) not in request.content.decode("latin-1")
    assert request.headers["Content-Type"] == "audio/mp4"
