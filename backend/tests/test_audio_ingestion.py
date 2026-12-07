"""AudioIngestionService: validation order, original preservation, metadata."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from app.core.config import Settings
from app.ml.errors import (
    AudioProcessingError,
    AudioTooLargeError,
    CorruptedAudioError,
    UnsupportedAudioFormatError,
)
from app.services.ingestion import AudioIngestionService


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "_env_file": None,
        "app_env": "test",
        "log_json": False,
        "data_dir": tmp_path / "data",
        "audio_short_duration_s": 0.5,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_ingest_preserves_original_and_returns_result(
    audio_files: dict[str, Path], tmp_path: Path, ffmpeg_binaries: object
) -> None:
    service = AudioIngestionService(make_settings(tmp_path))

    result = service.ingest_path(audio_files["mp3"], declared_mime_type="audio/mpeg")

    assert result.original_path.is_file()
    assert result.original_path.name == "original.mp3"
    assert result.original_path.read_bytes() == audio_files["mp3"].read_bytes()
    assert result.preprocessed.processed_path.is_file()
    assert result.preprocessed.sample_rate == 16_000
    assert result.recording_id
    # Original and processed artifacts live in separate files.
    assert result.original_path != result.preprocessed.processed_path
    assert result.preprocessed.processed_path.parent.name == "processed"


def test_metadata_file_records_provenance(
    audio_files: dict[str, Path], tmp_path: Path, ffmpeg_binaries: object
) -> None:
    service = AudioIngestionService(make_settings(tmp_path))

    result = service.ingest_path(audio_files["wav"], declared_mime_type="audio/wav")
    metadata = json.loads(result.metadata_path.read_text(encoding="utf-8"))

    assert metadata["recording_id"] == result.recording_id
    assert metadata["filename"] == "meeting.wav"
    assert metadata["declared_mime_type"] == "audio/wav"
    assert metadata["original_sha256"] == hashlib.sha256(audio_files["wav"].read_bytes()).hexdigest()
    assert metadata["preprocessing"]["sample_rate"] == 16_000
    assert metadata["preprocessing"]["duration_s"] > 0
    assert "warnings" in metadata["preprocessing"]
    assert metadata["created_at"].endswith("+00:00")


def test_unsupported_extension_is_rejected_before_storage(
    audio_files: dict[str, Path], tmp_path: Path
) -> None:
    service = AudioIngestionService(make_settings(tmp_path))
    flac = audio_files["root"] / "song.flac"
    flac.write_bytes(b"fLaC" + b"\x00" * 64)

    with pytest.raises(UnsupportedAudioFormatError):
        service.ingest_path(flac)

    assert not (tmp_path / "data" / "recordings").exists()


def test_declared_mime_mismatch_is_rejected(
    audio_files: dict[str, Path], tmp_path: Path
) -> None:
    service = AudioIngestionService(make_settings(tmp_path))

    with pytest.raises(UnsupportedAudioFormatError, match="does not match"):
        service.ingest_path(audio_files["mp3"], declared_mime_type="text/plain")


def test_generic_mime_type_is_accepted(
    audio_files: dict[str, Path], tmp_path: Path, ffmpeg_binaries: object
) -> None:
    service = AudioIngestionService(make_settings(tmp_path))

    result = service.ingest_path(
        audio_files["m4a"], declared_mime_type="application/octet-stream"
    )

    assert result.preprocessed.duration_s == pytest.approx(3.0, abs=0.2)


def test_oversized_upload_is_rejected(tmp_path: Path) -> None:
    service = AudioIngestionService(make_settings(tmp_path, max_upload_mb=1))
    big = tmp_path / "big.mp3"
    big.write_bytes(b"\x00" * (2 * 1024 * 1024))

    with pytest.raises(AudioTooLargeError, match="limit is 1 MB"):
        service.ingest_path(big)

    assert not (tmp_path / "data" / "recordings").exists()


def test_empty_file_is_rejected(tmp_path: Path) -> None:
    service = AudioIngestionService(make_settings(tmp_path))
    empty = tmp_path / "empty.wav"
    empty.write_bytes(b"")

    with pytest.raises(CorruptedAudioError, match="empty"):
        service.ingest_path(empty)


def test_non_audio_content_is_rejected(
    audio_files: dict[str, Path], tmp_path: Path
) -> None:
    service = AudioIngestionService(make_settings(tmp_path))

    with pytest.raises(CorruptedAudioError):
        service.ingest_path(audio_files["not_audio"])

    assert not (tmp_path / "data" / "recordings").exists()


def test_extension_content_mismatch_warns_but_processes(
    audio_files: dict[str, Path], tmp_path: Path, ffmpeg_binaries: object
) -> None:
    service = AudioIngestionService(make_settings(tmp_path))
    disguised = tmp_path / "actually_wav.mp3"
    disguised.write_bytes(audio_files["wav"].read_bytes())

    result = service.ingest_path(disguised)

    assert any("does not match the detected container" in w for w in result.preprocessed.warnings)
    assert result.preprocessed.sample_rate == 16_000


def test_duplicate_recording_id_is_rejected(
    audio_files: dict[str, Path], tmp_path: Path, ffmpeg_binaries: object
) -> None:
    service = AudioIngestionService(make_settings(tmp_path))
    service.ingest_path(audio_files["wav"], recording_id="fixed-id")

    with pytest.raises(AudioProcessingError, match="already exists"):
        service.ingest_path(audio_files["wav"], recording_id="fixed-id")


def test_ingest_bytes_works_for_in_memory_uploads(
    audio_files: dict[str, Path], tmp_path: Path, ffmpeg_binaries: object
) -> None:
    service = AudioIngestionService(make_settings(tmp_path))

    result = service.ingest_bytes(
        audio_files["mp3"].read_bytes(),
        filename="web-upload.mp3",
        declared_mime_type="audio/mpeg",
    )

    assert result.preprocessed.duration_s == pytest.approx(3.0, abs=0.2)
    assert json.loads(result.metadata_path.read_text(encoding="utf-8"))["filename"] == "web-upload.mp3"


def test_ingest_bytes_rejects_empty_payload(tmp_path: Path) -> None:
    service = AudioIngestionService(make_settings(tmp_path))

    with pytest.raises(CorruptedAudioError):
        service.ingest_bytes(b"", filename="empty.mp3")


def test_preprocessing_failure_is_recorded(
    audio_files: dict[str, Path], tmp_path: Path, ffmpeg_binaries: object
) -> None:
    from app.ml.errors import EmptyAudioError

    service = AudioIngestionService(make_settings(tmp_path))

    with pytest.raises(EmptyAudioError):
        service.ingest_path(audio_files["silent"], recording_id="failed-run")

    failure_path = tmp_path / "data" / "recordings" / "failed-run" / "failure.json"
    payload = json.loads(failure_path.read_text(encoding="utf-8"))
    assert payload["error"]["type"] == "EmptyAudioError"
    assert "no usable audio" in payload["error"]["message"]
    # The accepted original is kept alongside the reason it failed.
    assert (tmp_path / "data" / "recordings" / "failed-run" / "original.wav").is_file()


def test_recording_directory_layout(
    audio_files: dict[str, Path], tmp_path: Path, ffmpeg_binaries: object
) -> None:
    service = AudioIngestionService(make_settings(tmp_path))

    result = service.ingest_path(audio_files["wav"], recording_id="layout-test")
    directory = tmp_path / "data" / "recordings" / "layout-test"

    assert (directory / "original.wav").is_file()
    assert (directory / "processed" / "audio.wav").is_file()
    assert (directory / "preprocessing.json").is_file()
    assert result.original_path == (directory / "original.wav").resolve()
