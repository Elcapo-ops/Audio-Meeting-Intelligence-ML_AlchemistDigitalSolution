"""QA: audio upload and format validation (module M1).

Audio bytes are generated at test time with NumPy/SoundFile and encoded with the
real FFmpeg binary; nothing binary is committed. These tests exercise the real
ingestion service (extension, MIME, size, ffprobe content validation and
preprocessing) plus the upload use case (dedupe, job enqueue, storage backend).

Nothing reads ``backend/.env``: settings are constructed explicitly.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from app.core.config import Settings
from app.core.errors import InvalidInputError
from app.domain.meeting import MeetingStatus
from app.repositories.analysis import LocalAnalysisRepository
from app.repositories.meetings import LocalMeetingRepository
from app.repositories.minutes import resolve_minutes_repository
from app.services.ingestion import AudioIngestionService
from app.services.meetings import MeetingService
from app.storage.originals import LocalOriginalStore

from tests.audio_helpers import encode, write_silence, write_tone

NOW = datetime(2026, 4, 1, 8, 0, tzinfo=UTC)


class StubJobs:
    """Records submitted job ids instead of enqueueing on Redis/inline threads."""

    def __init__(self) -> None:
        self.submitted: list[str] = []

    def submit(self, meeting_id: str) -> str:
        self.submitted.append(meeting_id)
        return f"job-{meeting_id}"


def _service(tmp_path: Path) -> MeetingService:
    settings = Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        queue_backend="inline",
        data_dir=tmp_path,
        max_upload_mb=5,
        supabase_url=None,
        supabase_service_role_key=None,
    )
    return MeetingService(
        settings=settings,
        repository=LocalMeetingRepository(tmp_path / "meetings"),
        ingestion=AudioIngestionService(settings),
        jobs=StubJobs(),
        analysis=LocalAnalysisRepository(settings.recordings_dir),
        minutes=resolve_minutes_repository(
            settings, recordings_root=settings.recordings_dir
        ),
        storage=None,
        clock=lambda: NOW,
    )


# ---------------------------------------------------------------------------
# Accepted formats and containers
# ---------------------------------------------------------------------------


def test_wav_upload_is_accepted_and_stored(tmp_path) -> None:
    service = _service(tmp_path)
    path = tmp_path / "meeting.wav"
    write_tone(path)

    outcome = service.analyze_upload(
        data=path.read_bytes(), filename="meeting.wav", declared_mime_type="audio/wav"
    )

    assert outcome.meeting.meeting_id
    assert outcome.meeting.status is MeetingStatus.QUEUED
    assert outcome.duplicate is False
    assert outcome.job_id == f"job-{outcome.meeting.meeting_id}"
    original = settings_storage(tmp_path, outcome.meeting.recording_id, ".wav")
    assert original.is_file()
    assert (tmp_path / "recordings" / outcome.meeting.recording_id / "preprocessing.json").is_file()


def test_mp3_upload_is_accepted(tmp_path, ffmpeg_binaries) -> None:
    service = _service(tmp_path)
    wav = write_tone(tmp_path / "source.wav", frequency=441.0)
    mp3 = encode(
        ffmpeg_binaries, wav, tmp_path / "meeting.mp3", "-c:a", "libmp3lame", "-b:a", "128k"
    )

    outcome = service.analyze_upload(
        data=mp3.read_bytes(), filename="meeting.mp3", declared_mime_type="audio/mpeg"
    )

    assert outcome.duplicate is False
    assert settings_storage(tmp_path, outcome.meeting.recording_id, ".mp3").is_file()


def test_m4a_upload_is_accepted(tmp_path, ffmpeg_binaries) -> None:
    service = _service(tmp_path)
    wav = write_tone(tmp_path / "source.wav", frequency=442.0)
    m4a = encode(
        ffmpeg_binaries, wav, tmp_path / "meeting.m4a", "-c:a", "aac", "-b:a", "128k"
    )

    outcome = service.analyze_upload(
        data=m4a.read_bytes(), filename="meeting.m4a", declared_mime_type="audio/mp4"
    )

    assert outcome.duplicate is False
    assert settings_storage(tmp_path, outcome.meeting.recording_id, ".m4a").is_file()


def test_generic_mime_is_accepted_content_wins(tmp_path, ffmpeg_binaries) -> None:
    service = _service(tmp_path)
    wav = write_tone(tmp_path / "source.wav", frequency=443.0)
    blob = tmp_path / "file.wav"
    blob.write_bytes(wav.read_bytes())

    outcome = service.analyze_upload(
        data=blob.read_bytes(),
        filename="file.wav",
        declared_mime_type="application/octet-stream",
    )

    assert outcome.duplicate is False


# ---------------------------------------------------------------------------
# Rejected uploads
# ---------------------------------------------------------------------------


def test_unsupported_extension_is_rejected(tmp_path) -> None:
    service = _service(tmp_path)
    path = tmp_path / "notes.txt"
    path.write_bytes(b"not audio")

    with pytest.raises(InvalidInputError, match="Unsupported file type"):
        service.analyze_upload(
            data=path.read_bytes(), filename="notes.txt", declared_mime_type="text/plain"
        )


def test_mime_mismatch_is_rejected(tmp_path) -> None:
    service = _service(tmp_path)
    path = tmp_path / "weekly.wav"
    write_tone(path)

    with pytest.raises(InvalidInputError):
        service.analyze_upload(
            data=path.read_bytes(),
            filename="weekly.wav",
            declared_mime_type="audio/mpeg",
        )


def test_empty_upload_is_rejected(tmp_path) -> None:
    service = _service(tmp_path)

    with pytest.raises(InvalidInputError, match="empty"):
        service.analyze_upload(data=b"", filename="empty.wav", declared_mime_type="audio/wav")


def test_over_limit_upload_is_rejected(tmp_path) -> None:
    service = _service(tmp_path)
    oversized = b"x" * (5 * 1024 * 1024 + 1)

    with pytest.raises(InvalidInputError, match="larger than") as exc_info:
        service.analyze_upload(
            data=oversized, filename="big.wav", declared_mime_type="audio/wav"
        )

    assert exc_info.value.details["limit_mb"] == 5


def test_corrupted_file_is_rejected(tmp_path) -> None:
    service = _service(tmp_path)
    corrupted = tmp_path / "corrupted.mp3"
    corrupted.write_bytes(bytes(range(256)) * 64)

    with pytest.raises(InvalidInputError):
        service.analyze_upload(
            data=corrupted.read_bytes(),
            filename="corrupted.mp3",
            declared_mime_type="audio/mpeg",
        )


def test_text_file_renamed_to_mp3_is_rejected(tmp_path, ffmpeg_binaries) -> None:
    service = _service(tmp_path)
    not_audio = tmp_path / "notes.mp3"
    not_audio.write_text("this is not audio\n", encoding="utf-8")

    with pytest.raises(InvalidInputError):
        service.analyze_upload(
            data=not_audio.read_bytes(),
            filename="notes.mp3",
            declared_mime_type="audio/mpeg",
        )


def test_too_short_audio_is_rejected(tmp_path) -> None:
    service = _service(tmp_path)
    too_short = tmp_path / "too_short.wav"
    write_tone(too_short, seconds=0.3)  # below the 1.0 s minimum

    with pytest.raises(InvalidInputError, match="at least 1.00s"):
        service.analyze_upload(
            data=too_short.read_bytes(),
            filename="too_short.wav",
            declared_mime_type="audio/wav",
        )


# ---------------------------------------------------------------------------
# Silence and quality
# ---------------------------------------------------------------------------


def test_silent_audio_is_rejected_as_empty_audio(tmp_path) -> None:
    service = _service(tmp_path)
    silent = tmp_path / "silent.wav"
    write_silence(silent, seconds=5.0)

    with pytest.raises(InvalidInputError, match="no usable audio"):
        service.analyze_upload(
            data=silent.read_bytes(), filename="silent.wav", declared_mime_type="audio/wav"
        )


# ---------------------------------------------------------------------------
# Metadata, dedupe and storage
# ---------------------------------------------------------------------------


def test_metadata_records_size_and_sha256(tmp_path) -> None:
    service = _service(tmp_path)
    path = tmp_path / "weekly.wav"
    write_tone(path, frequency=444.0)
    size = path.stat().st_size

    outcome = service.analyze_upload(
        data=path.read_bytes(), filename="weekly.wav", declared_mime_type="audio/wav"
    )

    directory = LocalOriginalStore(tmp_path / "recordings").recording_dir(
        outcome.meeting.recording_id
    )
    metadata = directory / "preprocessing.json"
    assert metadata.is_file()
    import json

    payload = json.loads(metadata.read_text(encoding="utf-8"))
    assert payload["size_bytes"] == size
    assert len(payload["original_sha256"]) == 64


def test_duplicate_upload_returns_the_existing_meeting(tmp_path) -> None:
    service = _service(tmp_path)
    path = tmp_path / "weekly.wav"
    write_tone(path)
    data = path.read_bytes()

    first = service.analyze_upload(
        data=data, filename="weekly.wav", declared_mime_type="audio/wav"
    )
    second = service.analyze_upload(
        data=data, filename="weekly.wav", declared_mime_type="audio/wav"
    )

    assert second.duplicate is True
    assert second.meeting.meeting_id == first.meeting.meeting_id
    assert second.job_id == first.job_id


def test_bytes_upload_leaves_nothing_on_rejection(tmp_path) -> None:
    service = _service(tmp_path)
    corrupted = tmp_path / "corrupted.wav"
    corrupted.write_bytes(bytes(range(256)) * 32)

    with pytest.raises(InvalidInputError):
        service.analyze_upload(
            data=corrupted.read_bytes(),
            filename="corrupted.wav",
            declared_mime_type="audio/wav",
        )

    # A rejected upload must leave no recording behind in the store.
    recordings_root = tmp_path / "recordings"
    assert not recordings_root.exists() or not any(recordings_root.iterdir())


def settings_storage(tmp_path: Path, recording_id: str, extension: str) -> Path:
    return tmp_path / "recordings" / recording_id / f"original{extension.lower()}"
