"""Reusable ingestion service: validate an upload, keep the original, preprocess.

This is the entry point the future upload route and the CLI share. Validation
happens before anything is stored, so a rejected upload never leaves files behind.

Checks, in order:
1. extension against the supported set (MP3, WAV, M4A)
2. declared MIME type against the MIME types allowed for that extension
3. byte size (non-empty, within ``SAMCI_MAX_UPLOAD_MB``)
4. actual audio content via ffprobe (container, codec, stream, duration)
5. unknown container/extension mismatch -> warning, content wins
"""

from __future__ import annotations

import json
import tempfile
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import structlog

from app.core.config import Settings
from app.domain.audio import PreprocessingOptions, PreprocessingResult
from app.domain.serialization import to_jsonable
from app.ml.errors import (
    AudioProcessingError,
    AudioTooLargeError,
    CorruptedAudioError,
    UnsupportedAudioFormatError,
)
from app.ml.media import FFmpegBinaries, discover_ffmpeg, probe_audio
from app.ml.preprocessing import AudioPreprocessor
from app.storage.originals import LocalOriginalStore, OriginalStore

_log = structlog.get_logger("app.services.ingestion")

SUPPORTED_EXTENSIONS: Final[tuple[str, ...]] = (".mp3", ".wav", ".m4a")

# MIME types a browser or client may declare for each supported extension.
ALLOWED_MIME_TYPES: Final[dict[str, frozenset[str]]] = {
    ".mp3": frozenset({"audio/mpeg", "audio/mp3", "audio/mpeg3", "audio/x-mpeg-3"}),
    ".wav": frozenset({"audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave"}),
    ".m4a": frozenset({"audio/mp4", "audio/x-m4a", "audio/m4a", "video/mp4"}),
}

# Clients that do not know the type send these; content validation covers them.
GENERIC_MIME_TYPES: Final[frozenset[str]] = frozenset(
    {"", "application/octet-stream", "binary/octet-stream"}
)

# ffprobe format_name for each extension can be a comma-separated list.
_EXPECTED_CONTAINERS: Final[dict[str, frozenset[str]]] = {
    ".mp3": frozenset({"mp3"}),
    ".wav": frozenset({"wav"}),
    ".m4a": frozenset({"mov", "mp4", "m4a", "ipod", "3gp", "3g2", "mj2"}),
}


@dataclass(frozen=True, slots=True)
class IngestionResult:
    """Outcome of one ingestion: stored original, processed audio, metadata."""

    recording_id: str
    original_path: Path
    metadata_path: Path
    preprocessed: PreprocessingResult

    def to_dict(self) -> dict[str, Any]:
        return {
            "recording_id": self.recording_id,
            "original_path": str(self.original_path),
            "metadata_path": str(self.metadata_path),
            "preprocessing": self.preprocessed.to_dict(),
        }


class AudioIngestionService:
    """Validate, preserve and preprocess one recording."""

    def __init__(
        self,
        settings: Settings,
        *,
        preprocessor: AudioPreprocessor | None = None,
        store: OriginalStore | None = None,
        binaries: FFmpegBinaries | None = None,
    ) -> None:
        self._settings = settings
        self._binaries = binaries
        self._store = store or LocalOriginalStore(settings.recordings_dir)
        self._preprocessor = preprocessor or AudioPreprocessor(
            options=self.preprocessing_options(settings),
            ffmpeg_dir=settings.ffmpeg_dir,
        )

    @staticmethod
    def preprocessing_options(settings: Settings) -> PreprocessingOptions:
        """Map settings onto preprocessing knobs (single source of defaults)."""
        return PreprocessingOptions(
            target_sample_rate=settings.audio_target_sample_rate,
            target_channels=1,
            normalize=True,
            target_peak_dbfs=settings.audio_target_peak_dbfs,
            max_gain_db=settings.audio_max_gain_db,
            noise_reduction=settings.audio_noise_reduction,
            noise_reduction_db=settings.audio_noise_reduction_db,
            min_duration_s=settings.audio_min_duration_s,
            short_duration_s=settings.audio_short_duration_s,
        )

    @property
    def store(self) -> OriginalStore:
        return self._store

    def processed_audio_path(self, recording_id: str) -> Path:
        """Where preprocessing writes the 16 kHz mono WAV."""
        return self._store.recording_dir(recording_id) / "processed" / "audio.wav"

    def ensure_preprocessed(self, recording_id: str) -> Path:
        """Return the processed audio, recreating it from the original if lost.

        The upload request preprocesses once (so corrupt audio is rejected before
        a meeting exists). A worker retry may start on a machine that never saw
        that artifact, or after a volume was reset; this idempotent check makes
        the retry safe instead of failing on a missing file.
        """
        processed = self.processed_audio_path(recording_id)
        if processed.is_file():
            return processed

        directory = self._store.recording_dir(recording_id)
        originals = sorted(directory.glob("original.*"))
        if not originals:
            raise AudioProcessingError(
                f"No original audio for recording {recording_id!r}; cannot preprocess."
            )
        result = self._preprocessor.process(
            originals[0],
            processed.parent,
            filename=originals[0].name,
            declared_mime_type=None,
        )
        _log.info(
            "ingestion.reprocessed",
            recording_id=recording_id,
            duration_s=result.duration_s,
        )
        return result.processed_path

    def ingest_path(
        self,
        source: Path | str,
        *,
        filename: str | None = None,
        declared_mime_type: str | None = None,
        recording_id: str | None = None,
    ) -> IngestionResult:
        """Ingest a file already on disk."""
        source_path = Path(source)
        if not source_path.is_file():
            raise AudioProcessingError(f"Input file does not exist: {source_path}")

        display_name = filename or source_path.name
        extension = Path(display_name).suffix.lower()
        self._validate_extension(extension, display_name)
        self._validate_mime_type(declared_mime_type, extension)
        size_bytes = source_path.stat().st_size
        self._validate_size(size_bytes, display_name)

        binaries = self._binaries or discover_ffmpeg(self._settings.ffmpeg_dir)
        # Content validation: a text file renamed to .mp3 must be rejected here,
        # before it is stored or queued.
        actual_format = probe_audio(source_path, binaries)
        mismatch_warnings = self._content_warnings(extension, actual_format.container)

        rid = recording_id or uuid.uuid4().hex
        if self._store.recording_dir(rid).exists():
            raise AudioProcessingError(f"Recording {rid!r} already exists.")

        original_path, sha256 = self._store.save(source_path, rid, extension)
        processed_dir = self._store.recording_dir(rid) / "processed"

        try:
            result = self._preprocessor.process(
                original_path,
                processed_dir,
                filename=display_name,
                declared_mime_type=declared_mime_type,
            ).with_warnings(mismatch_warnings)
        except AudioProcessingError as exc:
            # The original was accepted but processing failed: keep the reason
            # next to it instead of discarding the context.
            self._write_failure(rid, display_name, declared_mime_type, exc)
            raise

        metadata_path = self._write_metadata(
            recording_id=rid,
            display_name=display_name,
            declared_mime_type=declared_mime_type,
            size_bytes=size_bytes,
            sha256=sha256,
            result=result,
        )

        _log.info(
            "ingestion.completed",
            recording_id=rid,
            filename=display_name,
            extension=extension,
            size_bytes=size_bytes,
            duration_s=result.duration_s,
            warnings=len(result.warnings),
        )
        return IngestionResult(
            recording_id=rid,
            original_path=original_path.resolve(),
            metadata_path=metadata_path.resolve(),
            preprocessed=result,
        )

    def ingest_bytes(
        self,
        data: bytes,
        *,
        filename: str,
        declared_mime_type: str | None = None,
        recording_id: str | None = None,
    ) -> IngestionResult:
        """Ingest an in-memory upload (what an ``UploadFile`` handler will use)."""
        if not data:
            raise CorruptedAudioError("The uploaded file is empty (0 bytes).")
        # Reject oversized payloads before writing them to disk.
        self._validate_size(len(data), filename)

        with tempfile.TemporaryDirectory(prefix="samci-upload-") as scratch:
            staged = Path(scratch) / Path(filename).name
            staged.write_bytes(data)
            return self.ingest_path(
                staged,
                filename=filename,
                declared_mime_type=declared_mime_type,
                recording_id=recording_id,
            )

    # -- validation --------------------------------------------------------

    def _validate_extension(self, extension: str, filename: str) -> None:
        if extension not in SUPPORTED_EXTENSIONS:
            supported = ", ".join(SUPPORTED_EXTENSIONS)
            raise UnsupportedAudioFormatError(
                f"Unsupported file type {extension or '(none)'!r} for {filename!r}. "
                f"Supported formats: {supported}."
            )

    def _validate_mime_type(self, declared: str | None, extension: str) -> None:
        if declared is None:
            return
        normalised = declared.split(";")[0].strip().lower()
        if normalised in GENERIC_MIME_TYPES:
            return
        allowed = ALLOWED_MIME_TYPES.get(extension, frozenset())
        if normalised not in allowed:
            raise UnsupportedAudioFormatError(
                f"Declared MIME type {normalised!r} does not match {extension}. "
                f"Allowed: {', '.join(sorted(allowed))}."
            )

    def _validate_size(self, size_bytes: int, filename: str) -> None:
        limit = self._settings.max_upload_mb * 1024 * 1024
        if size_bytes <= 0:
            raise CorruptedAudioError(f"{filename!r} is empty (0 bytes).")
        if size_bytes > limit:
            raise AudioTooLargeError(
                f"{filename!r} is {size_bytes / (1024 * 1024):.1f} MB; the limit is "
                f"{self._settings.max_upload_mb} MB."
            )

    @staticmethod
    def _content_warnings(extension: str, container: str) -> tuple[str, ...]:
        detected = {part.strip() for part in container.split(",") if part.strip()}
        expected = _EXPECTED_CONTAINERS.get(extension, frozenset())
        if detected and expected and not detected & expected:
            return (
                f"File extension {extension} does not match the detected container "
                f"{container!r}; the detected audio format was used.",
            )
        return ()

    # -- metadata ----------------------------------------------------------

    def _write_failure(
        self,
        recording_id: str,
        display_name: str,
        declared_mime_type: str | None,
        error: AudioProcessingError,
    ) -> Path:
        """Persist why an accepted file could not be preprocessed."""
        payload = {
            "recording_id": recording_id,
            "filename": display_name,
            "declared_mime_type": declared_mime_type,
            "failed_at": datetime.now(UTC).isoformat(),
            "error": {"type": type(error).__name__, "message": str(error)},
        }
        failure_path = self._store.recording_dir(recording_id) / "failure.json"
        failure_path.write_text(
            json.dumps(to_jsonable(payload), indent=2, ensure_ascii=False), encoding="utf-8"
        )
        _log.warning(
            "ingestion.failed",
            recording_id=recording_id,
            error_type=type(error).__name__,
            error=str(error),
        )
        return failure_path

    def _write_metadata(
        self,
        *,
        recording_id: str,
        display_name: str,
        declared_mime_type: str | None,
        size_bytes: int,
        sha256: str,
        result: PreprocessingResult,
    ) -> Path:
        payload = {
            "recording_id": recording_id,
            "filename": display_name,
            "declared_mime_type": declared_mime_type,
            "size_bytes": size_bytes,
            "original_sha256": sha256,
            "created_at": datetime.now(UTC).isoformat(),
            "preprocessing": result.to_dict(),
        }
        metadata_path = self._store.recording_dir(recording_id) / "preprocessing.json"
        metadata_path.write_text(
            json.dumps(to_jsonable(payload), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return metadata_path
