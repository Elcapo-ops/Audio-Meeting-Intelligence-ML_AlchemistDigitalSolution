"""QA: ASR inference boundary (module M3).

The model itself is Faster-Whisper; a real inference run is gated behind
``SAMCI_QA_REAL_ASR=1`` because the model download (and silero VAD download) can
take minutes and can hang on this host - see the project notes. Those runs are
recorded as skipped in CI, never fabricated.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.core.config import Settings
from app.domain.audio import PreprocessingOptions
from app.domain.transcript import (
    ASRModelInfo,
    LanguageDetection,
    TranscriptionMetrics,
    TranscriptionResult,
    TranscriptSegment,
)
from app.ml.asr import WhisperTranscriber
from app.ml.errors import EmptyTranscriptError, InvalidAudioInputError
from app.ml.preprocessing import AudioPreprocessor
from app.services.ingestion import AudioIngestionService
from app.services.transcription import TranscriptionService

from tests.audio_helpers import write_tone


class FakeTranscriber:
    """Stand-in model: every value it returns is controlled by the test."""

    def __init__(
        self,
        segments: tuple[TranscriptSegment, ...] = (),
        language: str = "en",
        warnings: tuple[str, ...] = (),
        fail_with: Exception | None = None,
    ) -> None:
        self.calls: list[tuple[Path, str | None]] = []
        self._segments = segments
        self._language = language
        self._warnings = warnings
        self._fail_with = fail_with

    def transcribe(self, audio_path, *, language=None, progress=None):
        self.calls.append((Path(audio_path), language))
        if self._fail_with is not None:
            raise self._fail_with
        if progress is not None:
            progress(
                type(
                    "ProgressEvent",
                    (),
                    {
                        "processed_s": 1.0,
                        "total_s": 2.0,
                        "ratio": 0.5,
                        "segment_count": 1,
                    },
                )()
            )
        return TranscriptionResult(
            audio_path=Path(audio_path),
            language=LanguageDetection(language=self._language, probability=0.99),
            segments=self._segments,
            model=ASRModelInfo(
                model="fake", device="cpu", compute_type="int8",
                beam_size=1, vad_filter=False, word_timestamps=False,
            ),
            metrics=TranscriptionMetrics(
                inference_time_s=0.12,
                audio_duration_s=2.0,
                audio_duration_after_vad_s=1.9,
                realtime_factor=16.7,
                segment_count=len(self._segments),
                character_count=20,
            ),
            warnings=self._warnings,
        )


def _segment(start=0.0, end=1.0, text="hello world", confidence=0.9):
    return TranscriptSegment(
        start_time=start, end_time=end, text=text, confidence=confidence,
        language="en", segment_id=0,
    )


# ---------------------------------------------------------------------------
# TranscriptionService boundary with a fake model
# ---------------------------------------------------------------------------


def test_transcribe_recording_persists_segments(tmp_path) -> None:
    segments = (_segment(0.0, 1.2, "hello world"), _segment(1.3, 2.5, "goodbye"))
    fake = FakeTranscriber(segments=segments)

    settings = Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        recordings_dir=str(tmp_path / "recordings"),
    )
    service = TranscriptionService(settings, transcriber=fake)

    audio = service.processed_audio_path("rec-1")
    audio.parent.mkdir(parents=True, exist_ok=True)
    audio.write_bytes(b"RIFF....WAVE")

    outcome = service.transcribe_recording("rec-1")

    assert outcome.recording_id == "rec-1"
    assert outcome.transcription_path.is_file()
    assert tuple(outcome.result.segments) == segments
    assert outcome.result.text == "hello world goodbye"
    assert outcome.result.metrics.segment_count == 2


def test_explicit_language_is_passed_through(tmp_path) -> None:
    fake = FakeTranscriber()
    settings = Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        recordings_dir=str(tmp_path / "recordings"),
        asr_language="fr",
    )
    service = TranscriptionService(settings, transcriber=fake)

    audio = service.processed_audio_path("rec-2")
    audio.parent.mkdir(parents=True, exist_ok=True)
    audio.write_bytes(b"RIFF....WAVE")

    service.transcribe_recording("rec-2", language="de")

    assert fake.calls == [(audio, "de")]


def test_progress_callback_receives_events(tmp_path) -> None:
    events = []
    fake = FakeTranscriber()

    def on_progress(event) -> None:
        events.append((event.processed_s, event.ratio, event.segment_count))

    settings = Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        recordings_dir=str(tmp_path / "recordings"),
    )
    service = TranscriptionService(settings, transcriber=fake)

    audio = service.processed_audio_path("rec-3")
    audio.parent.mkdir(parents=True, exist_ok=True)
    audio.write_bytes(b"RIFF....WAVE")

    service.transcribe_recording("rec-3", progress=on_progress)

    assert events == [(1.0, 0.5, 1)]


def test_missing_preprocessed_audio_raises(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        recordings_dir=str(tmp_path / "recordings"),
    )
    service = TranscriptionService(settings)

    with pytest.raises(InvalidAudioInputError, match="No preprocessed audio"):
        service.transcribe_recording("missing-recording")


def test_empty_transcript_is_propagated(tmp_path) -> None:
    fake = FakeTranscriber(fail_with=EmptyTranscriptError("no segments"))
    settings = Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        recordings_dir=str(tmp_path / "recordings"),
    )
    service = TranscriptionService(settings, transcriber=fake)

    audio = service.processed_audio_path("rec-4")
    audio.parent.mkdir(parents=True, exist_ok=True)
    audio.write_bytes(b"RIFF....WAVE")

    with pytest.raises(EmptyTranscriptError, match="no segments"):
        service.transcribe_recording("rec-4")


# ---------------------------------------------------------------------------
# Real inference (opt-in, never required)
# ---------------------------------------------------------------------------


_REAL_ASR = pytest.mark.skipif(
    "SAMCI_QA_REAL_ASR" not in os.environ,
    reason="real ASR inference requires SAMCI_QA_REAL_ASR (model download / VAD can hang)",
)


@_REAL_ASR
def test_real_inference_on_short_tone(tmp_path) -> None:
    """End-to-end real Faster-Whisper inference on a real preprocessed file.

    Only runs when SAMCI_QA_REAL_ASR is set. Uses VAD off so silero is not
    downloaded. Asserts properties of the measured result, never its exact text.
    """
    settings = Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        recordings_dir=str(tmp_path / "recordings"),
        asr_vad_filter=False,
    )

    source = write_tone(tmp_path / "source.wav", seconds=2.0)
    ingestion = AudioIngestionService(settings)
    ingested = ingestion.ingest_path(
        source, filename="source.wav", declared_mime_type="audio/wav",
        recording_id="rec-real",
    )
    processed = ingestion.ensure_preprocessed("rec-real")
    assert processed == ingested.preprocessed.processed_path
    assert processed.is_file()

    service = TranscriptionService(settings)
    outcome = service.transcribe_recording("rec-real")

    segments = outcome.result.segments
    assert len(segments) >= 1
    assert all(segment.text.strip() for segment in segments)
    assert all(segment.end_time > segment.start_time for segment in segments)
    assert outcome.result.metrics.inference_time_s > 0
    assert outcome.result.metrics.realtime_factor is not None
    assert outcome.result.metrics.realtime_factor > 0
    assert outcome.result.model.vad_filter is False
    print(
        "REAL_ASR segments=%d language=%s rt=%.2f"
        % (
            len(segments),
            outcome.result.language.language,
            outcome.result.metrics.realtime_factor,
        )
    )
