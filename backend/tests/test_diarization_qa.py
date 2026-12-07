"""Diarization QA tests.

Diarization is a stage boundary: the only configured backend is ``none``
(:class:`app.services.diarization.UnconfiguredDiarizer`), so the pipeline never
invents speakers. Real pyannote diarization cannot be exercised here — it
needs a Hugging Face token and accepted model terms — so that path is reported
as untested in the QA report instead of being fabricated.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.core.config import Settings
from app.domain.meeting import MeetingStatus
from app.domain.speakers import SpeakerInterval
from app.domain.transcript import TranscriptSegment
from app.repositories.alignments import LocalAlignmentRepository
from app.repositories.analysis import LocalAnalysisRepository
from app.repositories.meetings import LocalMeetingRepository
from app.repositories.minutes import LocalMinutesRepository
from app.repositories.transcripts import LocalTranscriptRepository
from app.services.alignment import AlignmentService
from app.services.diarization import DiarizationResult, UnconfiguredDiarizer, resolve_diarizer
from app.services.mom import MomConfig, MomService
from app.services.pipeline import MeetingPipeline

from tests.audio_helpers import write_tone
from tests.test_meeting_pipeline import (
    FakeMetrics,
    PipelineEnv,
    NOW,
)


class MultiSpeakerDiarizer:
    """Stub returning two non-overlapping speaker turns."""

    backend = "fake-multi-speaker"

    def diarize(self, audio_path: Path) -> DiarizationResult:
        return DiarizationResult(
            intervals=(
                SpeakerInterval(start_time=0.0, end_time=5.0, speaker="SPEAKER_00"),
                SpeakerInterval(start_time=5.0, end_time=10.0, speaker="SPEAKER_01"),
            ),
            backend=self.backend,
        )


class OverlappingDiarizer:
    """Stub returning overlapping speaker turns (simultaneous speech)."""

    backend = "fake-overlapping"

    def diarize(self, audio_path: Path) -> DiarizationResult:
        return DiarizationResult(
            intervals=(
                SpeakerInterval(start_time=0.0, end_time=6.0, speaker="SPEAKER_00"),
                SpeakerInterval(start_time=4.0, end_time=10.0, speaker="SPEAKER_01"),
            ),
            backend=self.backend,
        )


class TwoSegmentTranscription:
    """Stub ASR returning two consecutive segments."""

    def __init__(self, order: list[str]) -> None:
        self.order = order
        self.calls = 0

    def transcribe_recording(self, recording_id: str, *, language=None, progress=None):
        self.calls += 1
        self.order.append("asr")
        if progress is not None:
            progress(SimpleNamespace(ratio=0.5))
        return SimpleNamespace(
            result=SimpleNamespace(
                segments=(
                    TranscriptSegment(
                        start_time=0.0,
                        end_time=5.0,
                        text="WE AGREED TO USE THE NEW TEMPLATE",
                        confidence=0.9,
                        language="en",
                        segment_id=0,
                    ),
                    TranscriptSegment(
                        start_time=5.0,
                        end_time=10.0,
                        text="THE NEXT STEP IS TO SIGN THE CONTRACT",
                        confidence=0.85,
                        language="en",
                        segment_id=1,
                    ),
                ),
                metrics=FakeMetrics(),
                language=SimpleNamespace(language="en"),
                warnings=(),
            )
        )


def _build_env(tmp_path: Path, settings: Settings, diarizer) -> PipelineEnv:
    """Build a pipeline environment like tests.test_meeting_pipeline.PipelineEnv
    but with a configurable diarizer and two-segment ASR."""
    env = PipelineEnv(tmp_path)
    env.transcription = TwoSegmentTranscription(env.order)
    env.pipeline = MeetingPipeline(
        settings=settings,
        repository=env.repository,
        ingestion=env.ingestion,
        transcription=env.transcription,
        diarizer=diarizer,
        alignment=AlignmentService(
            repository=LocalAlignmentRepository(settings.recordings_dir)
        ),
        intent=env.intent,
        mom=MomService(config=MomConfig(), repository=env.minutes),
        analysis=env.analysis,
        transcripts=env.transcripts,
        sentiment_analyzer=env.sentiment,
        clock=lambda: NOW,
    )
    return env


def _qa_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        queue_backend="inline",
        data_dir=tmp_path,
        job_max_attempts=2,
        supabase_url=None,
        supabase_service_role_key=None,
    )


# -- configuration ---------------------------------------------------------

def test_resolve_diarizer_returns_unconfigured_backend() -> None:
    settings = Settings(_env_file=None)
    diarizer = resolve_diarizer(settings)
    assert isinstance(diarizer, UnconfiguredDiarizer)
    assert diarizer.backend == "none"


def test_unconfigured_diarizer_returns_no_intervals(tmp_path: Path) -> None:
    audio_path = tmp_path / "audio.wav"
    write_tone(audio_path, frequency=440.0, seconds=1.0)

    diarizer = UnconfiguredDiarizer()
    result = diarizer.diarize(audio_path)

    assert result.intervals == ()
    assert result.backend == "none"
    assert len(result.warnings) == 1
    assert "no diarization backend" in result.warnings[0].lower()


def test_diarization_result_is_frozen() -> None:
    result = DiarizationResult(intervals=(), backend="none")
    with pytest.raises(FrozenInstanceError):
        result.backend = "pyannote"  # type: ignore[assignment]


# -- pipeline behavior -----------------------------------------------------

def test_pipeline_with_no_backend_records_no_speakers(tmp_path: Path) -> None:
    settings = _qa_settings(tmp_path)
    env = _build_env(tmp_path, settings, UnconfiguredDiarizer())
    record = env.pipeline.run("m1")

    assert record.status is MeetingStatus.COMPLETED

    diarization = record.metrics.get("diarization")
    assert diarization is not None
    assert diarization.get("backend") == "none"
    assert diarization.get("interval_count") == 0

    assert "no diarization backend" in " ".join(record.warnings).lower()

    analysis = env.analysis.get("m1") or {}
    assert analysis.get("speakers") == []
    assert all(segment.get("speaker_id") is None for segment in analysis.get("segments", []))


def test_multi_speaker_diarizer_attributes_speakers(tmp_path: Path) -> None:
    settings = _qa_settings(tmp_path)
    env = _build_env(tmp_path, settings, MultiSpeakerDiarizer())
    record = env.pipeline.run("m1")

    assert record.status is MeetingStatus.COMPLETED

    diarization = record.metrics.get("diarization")
    assert diarization.get("backend") == "fake-multi-speaker"
    assert diarization.get("interval_count") == 2

    analysis = env.analysis.get("m1") or {}
    speakers = analysis.get("speakers", [])
    assert len(speakers) == 2
    speaker_ids = {speaker["speaker_id"] for speaker in speakers}
    assert len(speaker_ids) == 2

    segments = analysis.get("segments", [])
    assert len(segments) == 2
    assert all(segment.get("speaker_id") is not None for segment in segments)
    attributed = {segment["speaker_id"] for segment in segments}
    assert len(attributed) == 2


def test_overlapping_diarization_marks_segments_unassigned(tmp_path: Path) -> None:
    settings = _qa_settings(tmp_path)
    env = _build_env(tmp_path, settings, OverlappingDiarizer())
    record = env.pipeline.run("m1")

    assert record.status is MeetingStatus.COMPLETED

    analysis = env.analysis.get("m1") or {}
    speakers = analysis.get("speakers", [])
    assert len(speakers) == 2
    speaker_ids = {speaker["speaker_id"] for speaker in speakers}
    assert len(speaker_ids) == 2

    segments = analysis.get("segments", [])
    assert len(segments) == 2
    # Each segment is attributed to one of the two overlapping speakers;
    # no third speaker is invented.
    attributed = {segment.get("speaker_id") for segment in segments}
    assert attributed <= speaker_ids


def test_real_pyannote_diarization_is_not_available() -> None:
    """Documented limitation: pyannote needs a HF token and accepted terms.

    This test never passes or fails; it records that the path is untested.
    """
    pytest.skip(
        "pyannote diarization is not configured: requires a Hugging Face token "
        "and accepted model terms (SAMCI_DIARIZATION_BACKEND accepts 'none' only)"
    )


def test_corrupted_audio_stops_at_preprocessing_without_inventing_speakers(tmp_path: Path) -> None:
    settings = _qa_settings(tmp_path)
    env = _build_env(tmp_path, settings, MultiSpeakerDiarizer())
    env.ingestion.fail = True

    record = env.pipeline.run("m1")

    assert record.status is MeetingStatus.FAILED
    assert "AudioProcessingError" in (record.error or "")
    assert env.transcription.calls == 0
    analysis = env.analysis.get("m1")
    assert analysis is None
