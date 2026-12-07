"""Transcription use-case: preprocessed audio in, persisted transcript out.

The HTTP layer (meetings module) and the CLI both call this service; it resolves
the recording's processed audio through the storage adapter, transcribes and
persists the result through the repository protocol.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from app.core.config import Settings
from app.domain.transcript import TranscriptionResult
from app.ml.asr import WhisperTranscriber
from app.ml.base import ProgressCallback, Transcriber
from app.ml.errors import InvalidAudioInputError
from app.repositories.transcripts import LocalTranscriptRepository, TranscriptRepository
from app.storage.originals import LocalOriginalStore, OriginalStore

_log = structlog.get_logger("app.services.transcription")

PROCESSED_DIR = "processed"
PROCESSED_AUDIO = "audio.wav"


@dataclass(frozen=True, slots=True)
class TranscriptionOutcome:
    recording_id: str
    transcription_path: Path
    result: TranscriptionResult

    def to_dict(self) -> dict[str, Any]:
        return {
            "recording_id": self.recording_id,
            "transcription_path": str(self.transcription_path),
            "transcription": self.result.to_dict(),
        }


class TranscriptionService:
    """Transcribe one stored recording and persist its transcript."""

    def __init__(
        self,
        settings: Settings,
        *,
        transcriber: Transcriber | None = None,
        repository: TranscriptRepository | None = None,
        store: OriginalStore | None = None,
    ) -> None:
        self._settings = settings
        self._store = store or LocalOriginalStore(settings.recordings_dir)
        self._transcriber: Transcriber = transcriber or WhisperTranscriber(settings)
        self._repository = repository or LocalTranscriptRepository(settings.recordings_dir)

    @property
    def transcriber(self) -> Transcriber:
        return self._transcriber

    def processed_audio_path(self, recording_id: str) -> Path:
        return self._store.recording_dir(recording_id) / PROCESSED_DIR / PROCESSED_AUDIO

    def transcribe_recording(
        self,
        recording_id: str,
        *,
        language: str | None = None,
        progress: ProgressCallback | None = None,
    ) -> TranscriptionOutcome:
        audio_path = self.processed_audio_path(recording_id)
        if not audio_path.is_file():
            raise InvalidAudioInputError(
                f"No preprocessed audio for recording {recording_id!r} "
                f"({audio_path}). Run the ingestion/preprocessing step first."
            )

        result = self._transcriber.transcribe(audio_path, language=language, progress=progress)
        transcription_path = self._repository.save(recording_id, result.to_dict())

        _log.info(
            "transcription.completed",
            recording_id=recording_id,
            segments=result.metrics.segment_count,
            language=result.language.language,
            inference_time_s=result.metrics.inference_time_s,
            realtime_factor=result.metrics.realtime_factor,
            warnings=len(result.warnings),
        )
        return TranscriptionOutcome(
            recording_id=recording_id,
            transcription_path=transcription_path,
            result=result,
        )
