"""Pipeline tests: ordered stages, progress, retries and idempotency.

Model boundaries are faked; alignment, minutes generation and persistence are
the real implementations, so the test exercises the actual data flow.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from app.core.config import Settings
from app.core.errors import ConfigurationError
from app.domain.intent import (
    IntentAnnotatedSegment,
    IntentClassification,
    IntentLabel,
    IntentMetrics,
)
from app.domain.meeting import MeetingRecord, MeetingStatus, ProcessingStage
from app.domain.sentiment import SentimentMetrics, SentimentTimeline
from app.domain.transcript import TranscriptSegment
from app.ml.errors import AudioProcessingError
from app.repositories.alignments import LocalAlignmentRepository
from app.repositories.analysis import LocalAnalysisRepository
from app.repositories.meetings import LocalMeetingRepository
from app.repositories.minutes import LocalMinutesRepository
from app.repositories.transcripts import LocalTranscriptRepository
from app.services.alignment import AlignmentService
from app.services.diarization import DiarizationResult
from app.services.mom import MomConfig, MomService
from app.services.pipeline import MeetingPipeline, PipelineRetryableError, PipelineSkippedError
from app.services.sentiment import SentimentTransformerUnavailableError

NOW = datetime(2026, 4, 1, 8, 0, tzinfo=UTC)


class FakeMetrics:
    def to_dict(self) -> dict[str, Any]:
        return {"inference_time_s": 0.1, "segment_count": 1, "audio_duration_s": 5.0}


class FakeIngestion:
    def __init__(self, recordings_dir: Path) -> None:
        self.recordings_dir = recordings_dir
        self.fail = False
        self.calls = 0

    def ensure_preprocessed(self, recording_id: str) -> Path:
        self.calls += 1
        if self.fail:
            raise AudioProcessingError("The audio could not be decoded.")
        path = self.recordings_dir / recording_id / "processed" / "audio.wav"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"wav")
        return path


class FakeTranscription:
    def __init__(self, order: list[str]) -> None:
        self.order = order
        self.calls = 0
        self.fail = False

    def transcribe_recording(self, recording_id: str, *, language=None, progress=None):
        self.calls += 1
        self.order.append("asr")
        if self.fail:
            raise RuntimeError("ASR backend crashed")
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
                ),
                metrics=FakeMetrics(),
                language=SimpleNamespace(language="en"),
                warnings=("ASR warning",),
            )
        )


class FakeDiarizer:
    def __init__(self, order: list[str]) -> None:
        self.order = order

    def diarize(self, audio_path: Path) -> DiarizationResult:
        self.order.append("diarization")
        from app.domain.speakers import SpeakerInterval

        return DiarizationResult(
            intervals=(SpeakerInterval(start_time=0.0, end_time=5.0, speaker="A"),),
            backend="fake",
        )


class FakeIntent:
    def __init__(self, order: list[str]) -> None:
        self.order = order

    def annotate_transcript(self, segments):
        self.order.append("intent")
        annotated = tuple(
            IntentAnnotatedSegment(
                segment=segment,
                classification=IntentClassification(
                    label=IntentLabel.KEY_DECISION,
                    confidence=0.93,
                    model_version="fake",
                ),
            )
            for segment in segments
        )
        return annotated, IntentMetrics(
            segment_count=len(segments),
            classified_count=len(segments),
            model_version="fake",
            inference_time_s=0.01,
            label_counts={"key_decision": len(segments)},
            mean_confidence=0.93,
        )


class FakeSentiment:
    def __init__(self, order: list[str], *, unavailable: bool = False) -> None:
        self.order = order
        self.unavailable = unavailable

    def __call__(self, segments) -> SentimentMetrics:
        self.order.append("sentiment")
        if self.unavailable:
            raise SentimentTransformerUnavailableError("transformers is not installed")
        return SentimentMetrics(
            sentiment_timeline=SentimentTimeline(
                predictions=[
                    {
                        "start_ms": 0,
                        "end_ms": 5000,
                        "speaker_id": "S1",
                        "sentiment": "positive",
                        "confidence": 0.9,
                    }
                ],
                meeting_duration_ms=5000,
            ),
            model_version="fake",
            total_segments=len(segments),
            segments_with_sentiment=len(segments),
        )


class PipelineEnv:
    def __init__(
        self,
        tmp_path: Path,
        *,
        job_max_attempts: int = 2,
        sentiment_unavailable: bool = False,
    ) -> None:
        self.settings = Settings(
            _env_file=None,
            app_env="test",
            log_json=False,
            queue_backend="inline",
            data_dir=tmp_path,
            job_max_attempts=job_max_attempts,
            supabase_url=None,
            supabase_service_role_key=None,
        )
        self.repository = LocalMeetingRepository(tmp_path / "meetings")
        self.transcripts = LocalTranscriptRepository(self.settings.recordings_dir)
        self.analysis = LocalAnalysisRepository(self.settings.recordings_dir)
        self.minutes = LocalMinutesRepository(self.settings.recordings_dir)
        self.order: list[str] = []
        self.ingestion = FakeIngestion(self.settings.recordings_dir)
        self.transcription = FakeTranscription(self.order)
        self.diarizer = FakeDiarizer(self.order)
        self.intent = FakeIntent(self.order)
        self.sentiment = FakeSentiment(self.order, unavailable=sentiment_unavailable)

        self.repository.save(
            MeetingRecord(
                meeting_id="m1",
                recording_id="m1",
                filename="weekly.mp3",
                sha256="sha",
                size_bytes=len(b"audio"),
                status=MeetingStatus.QUEUED,
                created_at=NOW,
                updated_at=NOW,
            )
        )

        self.pipeline = MeetingPipeline(
            settings=self.settings,
            repository=self.repository,
            ingestion=self.ingestion,
            transcription=self.transcription,
            diarizer=self.diarizer,
            alignment=AlignmentService(
                repository=LocalAlignmentRepository(self.settings.recordings_dir)
            ),
            intent=self.intent,
            mom=MomService(config=MomConfig(), repository=self.minutes),
            analysis=self.analysis,
            transcripts=self.transcripts,
            sentiment_analyzer=self.sentiment,
            clock=lambda: NOW,
        )


@pytest.fixture()
def env(tmp_path: Path) -> PipelineEnv:
    return PipelineEnv(tmp_path)


def test_pipeline_runs_stages_in_order_and_persists_everything(env: PipelineEnv) -> None:
    record = env.pipeline.run("m1")

    assert record.status is MeetingStatus.COMPLETED
    assert record.stage is ProcessingStage.DONE
    assert record.progress == 100
    assert record.attempts == 1
    assert record.completed_at == NOW
    assert env.order == ["asr", "diarization", "intent", "sentiment"]

    timings = record.metrics["stage_timings_s"]
    assert set(timings) == {
        "preprocessing",
        "asr",
        "diarization",
        "alignment",
        "intent",
        "sentiment",
        "mom",
        "persistence",
    }
    assert record.metrics["counts"]["decision_count"] == 1
    assert record.metrics["transcription"]["segment_count"] == 1
    assert record.metrics["diarization"] == {"backend": "fake", "interval_count": 1}
    assert "ASR warning" in record.warnings

    analysis = env.analysis.get("m1")
    assert analysis is not None
    segment = analysis["segments"][0]
    assert segment["speaker_id"]
    assert segment["intent_label"] == "KEY_DECISION"
    assert segment["sentiment"] == "positive"
    assert analysis["speakers"][0]["speaking_time_s"] == 5.0
    assert analysis["sentiment"]["model_version"] == "fake"

    minutes = env.minutes.get("m1")
    assert minutes is not None
    assert minutes["meeting_id"] == "m1"
    assert minutes["decisions"][0]["decision"] == "WE AGREED TO USE THE NEW TEMPLATE"


def test_existing_transcript_is_reused_instead_of_transcribing_again(
    env: PipelineEnv,
) -> None:
    env.transcripts.save(
        "m1",
        {
            "segments": [
                {
                    "id": 0,
                    "start_time": 0.0,
                    "end_time": 5.0,
                    "text": "WE AGREED TO USE THE NEW TEMPLATE",
                    "confidence": 0.9,
                    "language": "en",
                    "words": [],
                }
            ],
            "metrics": {"segment_count": 1},
            "language": {"language": "en"},
            "warnings": [],
        },
    )
    env.transcription.fail = True  # would fail the run if it were called

    record = env.pipeline.run("m1")

    assert record.status is MeetingStatus.COMPLETED
    assert env.transcription.calls == 0


def test_transient_failure_is_recorded_and_retried(env: PipelineEnv) -> None:
    env.transcription.fail = True

    with pytest.raises(PipelineRetryableError, match="ASR backend crashed"):
        env.pipeline.run("m1")

    failed = env.repository.get("m1")
    assert failed is not None
    assert failed.status is MeetingStatus.FAILED
    assert failed.stage is ProcessingStage.ASR
    assert failed.attempts == 1
    assert "RuntimeError" in (failed.error or "")

    env.transcription.fail = False
    completed = env.pipeline.run("m1")
    assert completed.status is MeetingStatus.COMPLETED
    assert completed.attempts == 2


def test_unrecoverable_input_failure_stops_immediately(env: PipelineEnv) -> None:
    env.ingestion.fail = True

    record = env.pipeline.run("m1")  # no retry signal for bad audio

    assert record.status is MeetingStatus.FAILED
    assert record.stage is ProcessingStage.PREPROCESSING
    assert "AudioProcessingError" in (record.error or "")
    assert env.transcription.calls == 0


def test_attempt_budget_is_not_exceeded(tmp_path: Path) -> None:
    env = PipelineEnv(tmp_path, job_max_attempts=1)
    env.transcription.fail = True

    record = env.pipeline.run("m1")

    assert record.status is MeetingStatus.FAILED
    assert record.attempts == 1
    assert env.repository.claim("m1", max_attempts=1) is None


def test_completed_or_processing_meeting_is_not_processed_twice(env: PipelineEnv) -> None:
    env.repository.save(env.repository.get("m1").advance(status=MeetingStatus.PROCESSING))

    record = env.pipeline.run("m1")

    assert record.status is MeetingStatus.PROCESSING
    assert env.transcription.calls == 0

    # A completed meeting is a no-op even if the queue delivers the job again.
    env.repository.save(record.advance(status=MeetingStatus.COMPLETED, progress=100))
    assert env.pipeline.run("m1").status is MeetingStatus.COMPLETED
    assert env.transcription.calls == 0


def test_sentiment_unavailability_does_not_fail_the_meeting(tmp_path: Path) -> None:
    env = PipelineEnv(tmp_path, sentiment_unavailable=True)

    record = env.pipeline.run("m1")

    assert record.status is MeetingStatus.COMPLETED
    assert any("Sentiment analysis was skipped" in warning for warning in record.warnings)
    analysis = env.analysis.get("m1")
    assert analysis is not None
    assert analysis["segments"][0]["sentiment"] is None


def test_diarization_failure_does_not_fail_the_meeting(env: PipelineEnv) -> None:
    def explode(audio_path: Path) -> DiarizationResult:
        raise ConfigurationError("pyannote model terms were not accepted")

    env.diarizer.diarize = explode

    record = env.pipeline.run("m1")

    assert record.status is MeetingStatus.COMPLETED
    assert record.metrics["diarization"]["interval_count"] == 0
    assert any("diarization failed" in warning for warning in record.warnings)
    analysis = env.analysis.get("m1")
    assert analysis is not None
    assert analysis["segments"][0]["speaker_id"] is None


def test_missing_meeting_raises(env: PipelineEnv) -> None:
    with pytest.raises(PipelineSkippedError):
        env.pipeline.run("does-not-exist")
