"""Shared test fixtures.

Tests never read ``backend/.env``: settings are constructed explicitly so the
suite is deterministic on any machine and cannot pick up real credentials.

Audio fixtures are generated with NumPy/SoundFile and encoded to MP3/M4A with the
real FFmpeg binary - no binary blobs are committed to the repository.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from app.core.config import Settings
from app.ml.errors import FFmpegNotFoundError
from app.ml.media import FFmpegBinaries, discover_ffmpeg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.audio_helpers import encode, write_silence, write_tone

# ``backend/.env`` may hold live credentials and importing ``app.main`` builds
# the module-level ASGI app, which connects to the configured database. Neutralise
# the environment first so the suite never talks to a real database, bucket or
# queue. Environment values take precedence over the .env file.
os.environ.update(
    {
        "SAMCI_DATABASE_URL": "",
        "SAMCI_SUPABASE_URL": "",
        "SAMCI_SUPABASE_ANON_KEY": "",
        "SAMCI_SUPABASE_SERVICE_ROLE_KEY": "",
        "SAMCI_HF_TOKEN": "",
        "SAMCI_QUEUE_BACKEND": "inline",
        "SAMCI_DIARIZATION_BACKEND": "none",
        "SAMCI_REDIS_URL": "redis://127.0.0.1:6399/0",
    }
)

# ---------------------------------------------------------------------------
# API fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def app_settings() -> Settings:
    """Deterministic settings: no queue backend, console logs, no .env file."""
    return Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        queue_backend="inline",
        redis_url="redis://127.0.0.1:6399/0",
        redis_socket_timeout=0.5,
    )


@pytest.fixture()
def app(app_settings: Settings) -> FastAPI:
    # Imported here (not at module import) so the environment neutralisation
    # above runs before ``app.main`` builds its module-level app.
    from app.main import create_app

    return create_app(app_settings)


@pytest.fixture()
def client(app: FastAPI) -> Iterator[TestClient]:
    # The context manager is required so the lifespan hooks run.
    with TestClient(app) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# Audio fixtures (module M1)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def ffmpeg_binaries() -> FFmpegBinaries:
    """Real FFmpeg binaries; skips audio tests on machines without FFmpeg."""
    try:
        return discover_ffmpeg()
    except FFmpegNotFoundError as exc:
        pytest.skip(f"FFmpeg is required for audio tests: {exc}")


@pytest.fixture(scope="session")
def audio_files(tmp_path_factory: pytest.TempPathFactory, ffmpeg_binaries: FFmpegBinaries) -> dict[str, Path]:
    """A small corpus covering every supported format and failure mode."""
    root = tmp_path_factory.mktemp("audio-fixtures")

    wav = write_tone(root / "meeting.wav")
    mp3 = encode(ffmpeg_binaries, wav, root / "meeting.mp3", "-c:a", "libmp3lame", "-b:a", "128k")
    m4a = encode(ffmpeg_binaries, wav, root / "meeting.m4a", "-c:a", "aac", "-b:a", "128k")

    corrupted = root / "corrupted.mp3"
    corrupted.write_bytes(bytes(range(256)) * 64)

    not_audio = root / "notes.mp3"
    not_audio.write_text("this is not audio\n", encoding="utf-8")

    return {
        "wav": wav,
        "mp3": mp3,
        "m4a": m4a,
        "silent": write_silence(root / "silent.wav"),
        "too_short": write_tone(root / "too_short.wav", seconds=0.3),
        "short": write_tone(root / "short.wav", seconds=4.0),
        "quiet": write_tone(root / "quiet.wav", seconds=3.0, amplitude=0.02),
        "loud": write_tone(root / "loud.wav", seconds=3.0, amplitude=0.999),
        "corrupted": corrupted,
        "not_audio": not_audio,
        "root": root,
    }
