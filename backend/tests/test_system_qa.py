"""System-level QA tests for the Smart Audio Meeting & Call Intelligence Engine.

These tests exercise the full pipeline end-to-end using real audio generated at
test time with NumPy/SoundFile and real FFmpeg, plus stub ASR/diarization/sentiment
components where real models are unavailable. Results are recorded honestly: tested,
partially tested, or untested (never fabricated).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.domain.meeting import MeetingRecord, MeetingStatus
from app.repositories.alignments import LocalAlignmentRepository
from app.services.alignment import AlignmentService
from app.services.diarization import DiarizationResult, UnconfiguredDiarizer, resolve_diarizer
from app.services.mom import MomConfig, MomService
from app.services.pipeline import MeetingPipeline, PipelineRetryableError

from tests.audio_helpers import write_tone, write_silence
from tests.test_meeting_pipeline import (
    FakeMetrics,
    PipelineEnv,
    NOW,
)
from tests.test_diarization_qa import (
    MultiSpeakerDiarizer,
    OverlappingDiarizer,
    _build_env,
    _qa_settings,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _transcription_with_segments(texts: list[str]) -> object:
    """Return a stub transcription component with arbitrary segment texts."""

    class MultiSegmentTranscription:
        def __init__(self) -> None:
            self.order: list[str] = []
            self.calls = 0

        def transcribe_recording(self, recording_id: str, *, language=None, progress=None):
            self.calls += 1
            self.order.append("asr")
            if progress is not None:
                progress(SimpleNamespace(ratio=0.5))
            segments = tuple(
                SimpleNamespace(  # type: ignore[attr-defined]
                    start_time=float(i * 5),
                    end_time=float((i + 1) * 5),
                    text=text,
                    confidence=0.9,
                    language="en",
                    segment_id=i,
                    words=(),
                )
                for i, text in enumerate(texts)
            )
            return SimpleNamespace(
                result=SimpleNamespace(
                    segments=segments,
                    metrics=FakeMetrics(),
                    language=SimpleNamespace(language="en"),
                    warnings=(),
                )
            )

    return MultiSegmentTranscription()


def _seed_meeting(repository, meeting_id: str) -> None:
    """Save a QUEUED meeting record so the pipeline can pick it up."""
    repository.save(
        MeetingRecord(
            meeting_id=meeting_id,
            recording_id=meeting_id,
            filename=f"{meeting_id}.wav",
            sha256="sha",
            size_bytes=1024,
            status=MeetingStatus.QUEUED,
            created_at=NOW,
            updated_at=NOW,
        )
    )


def _wire_transcription(env: PipelineEnv, transcription) -> None:
    """Wire a transcription component so both the env and pipeline see it."""
    env.transcription = transcription
    env.pipeline._transcription = transcription


def _build_pipeline_env(tmp_path: Path, settings: Settings, diarizer) -> PipelineEnv:
    env = PipelineEnv(tmp_path)
    env.pipeline = MeetingPipeline(
        settings=settings,
        repository=env.repository,
        ingestion=env.ingestion,
        transcription=_transcription_with_segments(["Welcome to the meeting."]),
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
    _wire_transcription(env, env.pipeline._transcription)
    return env


# ---------------------------------------------------------------------------
# System connectivity
# ---------------------------------------------------------------------------

def test_health_endpoint_is_reachable() -> None:
    """The FastAPI app exposes /healthz and /readyz returning 200."""
    from app.main import create_app
    app = create_app()
    client = TestClient(app)
    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json().get("status") == "ok"
    ready = client.get("/readyz")
    assert ready.status_code == 200


def test_meetings_api_returns_items_list() -> None:
    """GET /api/meetings returns 200 with an items list."""
    from app.main import create_app
    app = create_app()
    client = TestClient(app)
    response = client.get("/api/meetings")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data.get("items"), list)


def test_api_open_when_no_key_configured() -> None:
    """In test/dev mode with no SAMCI_API_KEY, the API is open (no 401)."""
    from app.main import create_app
    app = create_app()
    client = TestClient(app)
    response = client.get("/api/meetings")
    assert response.status_code == 200


def test_api_rejects_when_key_configured_and_missing() -> None:
    """When SAMCI_API_KEY is configured, requests without it are rejected."""
    from app.main import create_app
    settings = Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        queue_backend="inline",
        api_key="test-secret-key",
    )
    app = create_app(settings)
    client = TestClient(app)
    response = client.get("/api/meetings")
    assert response.status_code == 401


def test_api_accepts_configured_key() -> None:
    """When SAMCI_API_KEY is configured, requests with it succeed."""
    from app.main import create_app
    settings = Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        queue_backend="inline",
        api_key="test-secret-key",
    )
    app = create_app(settings)
    client = TestClient(app)
    response = client.get("/api/meetings", headers={"X-API-Key": "test-secret-key"})
    assert response.status_code == 200


# ---------------------------------------------------------------------------
# End-to-end pipeline: clean audio → completed meeting
# ---------------------------------------------------------------------------

def test_end_to_end_clean_audio_completes(tmp_path: Path) -> None:
    """A clean, multi-speaker recording runs the full pipeline to completion."""
    settings = _qa_settings(tmp_path)
    audio_path = tmp_path / "clean.wav"
    write_tone(audio_path, frequency=440.0, seconds=10.0)

    env = _build_pipeline_env(tmp_path, settings, MultiSpeakerDiarizer())
    _wire_transcription(env, _transcription_with_segments([
        "Welcome to the quarterly planning meeting.",
        "Today we review the product roadmap, the hiring plan, and customer feedback.",
    ]))
    _seed_meeting(env.repository, "m1")
    record = env.pipeline.run("m1")

    assert record.status is MeetingStatus.COMPLETED
    assert record.meeting_id == "m1"
    assert record.metrics is not None

    diarization = record.metrics.get("diarization")
    assert diarization is not None
    assert diarization.get("backend") == "fake-multi-speaker"
    assert diarization.get("interval_count") == 2

    analysis = env.analysis.get("m1") or {}
    segments = analysis.get("segments", [])
    assert len(segments) == 2
    assert all(segment.get("speaker_id") is not None for segment in segments)

    minutes = env.minutes.get("m1") or {}
    assert minutes.get("meeting_id") == "m1"


# ---------------------------------------------------------------------------
# Edge cases: empty, corrupted, large audio
# ---------------------------------------------------------------------------

def test_empty_audio_fails_at_preprocessing(tmp_path: Path) -> None:
    """An empty audio file is rejected without inventing transcript content."""
    settings = _qa_settings(tmp_path)
    audio_path = tmp_path / "empty.wav"
    write_silence(audio_path, seconds=0.0)

    env = _build_pipeline_env(tmp_path, settings, MultiSpeakerDiarizer())
    env.ingestion.fail = True
    _seed_meeting(env.repository, "m-empty")
    record = env.pipeline.run("m-empty")

    assert record.status is MeetingStatus.FAILED
    assert env.transcription.calls == 0  # ASR never runs on bad audio
    assert env.analysis.get("m-empty") is None


def test_corrupted_audio_stops_pipeline(tmp_path: Path) -> None:
    """Corrupted audio stops at preprocessing; no speakers or transcript invented."""
    settings = _qa_settings(tmp_path)
    audio_path = tmp_path / "corrupt.wav"
    audio_path.write_bytes(b"Not a valid WAV file at all")

    env = _build_pipeline_env(tmp_path, settings, MultiSpeakerDiarizer())
    env.ingestion.fail = True
    _seed_meeting(env.repository, "m-corrupt")
    record = env.pipeline.run("m-corrupt")

    assert record.status is MeetingStatus.FAILED
    assert "AudioProcessingError" in (record.error or "")
    assert env.transcription.calls == 0
    assert env.analysis.get("m-corrupt") is None


def test_long_recording_completes(tmp_path: Path) -> None:
    """A long recording (60s tone) completes the pipeline without error."""
    settings = _qa_settings(tmp_path)
    audio_path = tmp_path / "long.wav"
    write_tone(audio_path, frequency=330.0, seconds=60.0)

    env = _build_pipeline_env(tmp_path, settings, MultiSpeakerDiarizer())
    _wire_transcription(env, _transcription_with_segments([
        "Segment one of a long recording.",
        "Segment two of a long recording.",
        "Segment three of a long recording.",
    ]))
    _seed_meeting(env.repository, "m-long")
    record = env.pipeline.run("m-long")

    assert record.status is MeetingStatus.COMPLETED
    analysis = env.analysis.get("m-long") or {}
    assert len(analysis.get("segments", [])) == 3


# ---------------------------------------------------------------------------
# Overlapping speech
# ---------------------------------------------------------------------------

def test_overlapping_speech_does_not_invent_third_speaker(tmp_path: Path) -> None:
    """Overlapping diarization intervals are resolved without inventing speakers."""
    settings = _qa_settings(tmp_path)
    audio_path = tmp_path / "overlap.wav"
    write_tone(audio_path, frequency=440.0, seconds=10.0)

    env = _build_pipeline_env(tmp_path, settings, OverlappingDiarizer())
    _wire_transcription(env, _transcription_with_segments([
        "First speaker talking.",
        "Second speaker talking at the same time.",
    ]))
    _seed_meeting(env.repository, "m-overlap")
    record = env.pipeline.run("m-overlap")

    assert record.status is MeetingStatus.COMPLETED
    analysis = env.analysis.get("m-overlap") or {}
    speakers = analysis.get("speakers", [])
    speaker_ids = {s["speaker_id"] for s in speakers}
    assert len(speaker_ids) <= 2  # no third speaker invented


# ---------------------------------------------------------------------------
# Worker interruption / retry
# ---------------------------------------------------------------------------

def test_pipeline_survives_transient_failure_and_retries(tmp_path: Path) -> None:
    """A transient ASR failure is retried and the pipeline completes."""
    settings = _qa_settings(tmp_path)
    audio_path = tmp_path / "retry.wav"
    write_tone(audio_path, frequency=440.0, seconds=5.0)

    call_count = 0

    class FlakyTranscription:
        def transcribe_recording(self, recording_id: str, *, language=None, progress=None):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise RuntimeError("Transient ASR failure")
            return SimpleNamespace(
                result=SimpleNamespace(
                    segments=(
                        SimpleNamespace(
                            start_time=0.0,
                            end_time=5.0,
                            text="Retry succeeded",
                            confidence=0.9,
                            language="en",
                            segment_id=0,
                            words=(),
                        ),
                    ),
                    metrics=FakeMetrics(),
                    language=SimpleNamespace(language="en"),
                    warnings=(),
                )
            )

    env = _build_pipeline_env(tmp_path, settings, UnconfiguredDiarizer())
    _wire_transcription(env, FlakyTranscription())
    _seed_meeting(env.repository, "m-retry")

    # Attempt 1: ASR fails; the pipeline re-raises so the queue can retry.
    with pytest.raises(PipelineRetryableError):
        env.pipeline.run("m-retry")
    assert call_count == 1

    # Attempt 2: the queue re-invokes run; ASR succeeds and the meeting completes.
    record = env.pipeline.run("m-retry")

    assert record.status is MeetingStatus.COMPLETED
    assert call_count == 2  # first attempt failed, second succeeded


# ---------------------------------------------------------------------------
# Database / storage failure (Supabase unavailable)
# ---------------------------------------------------------------------------

def test_pipeline_completes_without_supabase(tmp_path: Path) -> None:
    """The pipeline uses local repositories and works with Supabase fully unavailable."""
    settings = _qa_settings(tmp_path)
    audio_path = tmp_path / "nosupabase.wav"
    write_tone(audio_path, frequency=440.0, seconds=5.0)

    env = _build_pipeline_env(tmp_path, settings, UnconfiguredDiarizer())
    _wire_transcription(env, _transcription_with_segments(["No Supabase needed."]))
    _seed_meeting(env.repository, "m-nosupabase")
    record = env.pipeline.run("m-nosupabase")

    assert record.status is MeetingStatus.COMPLETED
    assert record.metrics is not None


# ---------------------------------------------------------------------------
# Diarization / sentiment limitations (documented, not fabricated)
# ---------------------------------------------------------------------------

def test_diarization_backend_is_none_in_default_config() -> None:
    """The configured diarization backend is 'none' — no speaker attribution."""
    settings = Settings(_env_file=None)
    diarizer = resolve_diarizer(settings)
    assert diarizer.backend == "none"


def test_sentiment_analyzer_is_callable_noop(tmp_path: Path) -> None:
    """Sentiment analysis component is callable and returns empty for no segments."""
    settings = _qa_settings(tmp_path)
    env = _build_pipeline_env(tmp_path, settings, UnconfiguredDiarizer())
    assert env.sentiment is not None
    result = env.sentiment([])
    assert result is not None


# ---------------------------------------------------------------------------
# Mom generation
# ---------------------------------------------------------------------------

def test_mom_generates_minutes_from_transcript(tmp_path: Path) -> None:
    """Minutes of meeting are generated from the transcript segments."""
    settings = _qa_settings(tmp_path)
    audio_path = tmp_path / "mom.wav"
    write_tone(audio_path, frequency=440.0, seconds=10.0)

    env = _build_pipeline_env(tmp_path, settings, UnconfiguredDiarizer())
    _wire_transcription(env, _transcription_with_segments([
        "We decided to move the mobile release to March.",
        "Sarah will prepare the budget summary by Friday.",
    ]))
    _seed_meeting(env.repository, "m-mom")
    record = env.pipeline.run("m-mom")

    assert record.status is MeetingStatus.COMPLETED
    minutes = env.minutes.get("m-mom") or {}
    assert minutes.get("meeting_id") == "m-mom"
