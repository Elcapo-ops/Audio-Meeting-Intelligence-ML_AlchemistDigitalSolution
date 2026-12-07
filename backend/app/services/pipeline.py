"""Sequential meeting-processing workflow.

    preprocessing -> ASR -> diarization -> alignment -> intent -> sentiment -> MoM
    -> persistence

The worker (RQ over Redis, or the inline runner for development) calls
:meth:`MeetingPipeline.run` with a meeting id. Nothing here is imported by the
HTTP layer at request time, so model loading never happens inside a request.

Design guarantees
-----------------
* **Ordered, observable stages.** Every transition is written to the meeting
  record before the stage runs; ``GET /status`` reads that record.
* **Idempotent retries.** A retry re-enters the pipeline for the same meeting.
  An existing transcript is reused instead of paying for ASR again, and the
  processed audio is recreated from the stored original if it went missing.
* **Single owner.** ``claim`` moves queued/failed -> processing atomically and
  refuses while another attempt is processing or after the attempt budget is
  spent, so a duplicate enqueue cannot process the same meeting twice.
* **Honest failures.** A stage exception is recorded with the stage that failed.
  Errors that cannot improve on retry (bad audio, missing model) end the job;
  transient ones are re-raised so RQ retries them.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog

from app.core.config import Settings
from app.core.errors import ConfigurationError
from app.domain.alignment import AlignedTranscript
from app.domain.meeting import (
    STAGE_PROGRESS,
    MeetingRecord,
    MeetingStatus,
    ProcessingStage,
)
from app.domain.mom import IntentAnnotation, build_mom_input
from app.domain.sentiment import SentimentMetrics
from app.domain.sentiment import TranscriptSegment as SentimentSegment
from app.domain.transcript import TranscriptSegment
from app.ml.errors import AudioProcessingError
from app.repositories.alignments import LocalAlignmentRepository
from app.repositories.analysis import LocalAnalysisRepository
from app.repositories.meetings import MeetingRepository, resolve_meeting_repository
from app.repositories.minutes import MinutesPersistenceError, resolve_minutes_repository
from app.repositories.transcripts import LocalTranscriptRepository, TranscriptRepository
from app.services.alignment import AlignmentService
from app.services.diarization import (
    DiarizationResult,
    Diarizer,
    UnconfiguredDiarizer,
    resolve_diarizer,
)
from app.services.ingestion import AudioIngestionService
from app.services.intent import IntentModelNotAvailableError, IntentService
from app.services.mom import MomGenerationError, MomService
from app.services.sentiment import (
    SentimentServiceError,
    analyze_segments,
)
from app.services.transcription import TranscriptionService

_log = structlog.get_logger("app.services.pipeline")

#: Errors a retry cannot fix; the meeting is marked failed immediately.
NON_RETRYABLE: tuple[type[BaseException], ...] = (
    AudioProcessingError,
    IntentModelNotAvailableError,
    MomGenerationError,
    MinutesPersistenceError,
    FileNotFoundError,
)

class PipelineSkippedError(Exception):
    """The meeting cannot be processed in its current state."""


class PipelineRetryableError(RuntimeError):
    """A transient failure; the queue should retry this meeting."""


def _is_retryable(exc: BaseException) -> bool:
    return not isinstance(exc, NON_RETRYABLE)


def _now() -> datetime:
    return datetime.now(UTC)


__all__ = ["MeetingPipeline", "PipelineRetryableError", "PipelineSkippedError"]


def _ms(seconds: float | None) -> int:
    return int(round((seconds or 0.0) * 1000))


class MeetingPipeline:
    """Run every stage for one meeting and persist the result."""

    def __init__(
        self,
        *,
        settings: Settings,
        repository: MeetingRepository,
        ingestion: AudioIngestionService,
        transcription: TranscriptionService,
        diarizer: Diarizer,
        alignment: AlignmentService,
        intent: IntentService,
        mom: MomService,
        analysis: LocalAnalysisRepository,
        transcripts: TranscriptRepository | None = None,
        sentiment_analyzer: Callable[[list[SentimentSegment]], SentimentMetrics] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._settings = settings
        self._repository = repository
        self._ingestion = ingestion
        self._transcription = transcription
        self._diarizer = diarizer
        self._alignment = alignment
        self._intent = intent
        self._mom = mom
        self._analysis = analysis
        self._transcripts = transcripts or LocalTranscriptRepository(settings.recordings_dir)
        self._sentiment_analyzer = sentiment_analyzer or analyze_segments
        self._clock = clock or _now

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        repository: MeetingRepository | None = None,
        minutes_repository: Any | None = None,
        summarizer: Any | None = None,
    ) -> MeetingPipeline:
        """Build the production pipeline (models load lazily on first use)."""
        try:
            diarizer = resolve_diarizer(settings)
        except ConfigurationError as exc:
            # Speaker attribution is an enrichment, not a prerequisite: a missing
            # token must not stop a meeting from being transcribed and summarised.
            _log.warning(
                "pipeline.diarization_unconfigured",
                error=f"{type(exc).__name__}: {exc}",
            )
            diarizer = UnconfiguredDiarizer()
        return cls(
            settings=settings,
            repository=repository or resolve_meeting_repository(settings),
            ingestion=AudioIngestionService(settings),
            transcription=TranscriptionService(settings),
            diarizer=diarizer,
            alignment=AlignmentService(
                repository=LocalAlignmentRepository(settings.recordings_dir)
            ),
            intent=IntentService.from_settings(settings),
            mom=MomService.from_settings(
                settings,
                summarizer=summarizer,
                repository=minutes_repository
                or resolve_minutes_repository(
                    settings, recordings_root=settings.recordings_dir
                ),
            ),
            analysis=LocalAnalysisRepository(settings.recordings_dir),
        )

    # -- entrypoint --------------------------------------------------------

    def run(self, meeting_id: str) -> MeetingRecord:
        """Process one meeting. Returns the terminal record (completed/failed)."""
        record = self._repository.get(meeting_id)
        if record is None:
            raise PipelineSkippedError(f"meeting {meeting_id!r} does not exist")

        if record.status is MeetingStatus.COMPLETED:
            _log.info("pipeline.already_completed", meeting_id=meeting_id)
            return record

        claimed = self._repository.claim(
            meeting_id, max_attempts=self._settings.job_max_attempts, now=self._clock()
        )
        if claimed is None:
            current = self._repository.get(meeting_id) or record
            _log.info(
                "pipeline.skipped",
                meeting_id=meeting_id,
                status=current.status.value,
                attempts=current.attempts,
            )
            return current

        record = claimed
        timings: dict[str, float] = {}
        try:
            record = self._run_stages(record, timings)
        except Exception as exc:
            return self._fail(record, exc, timings)

        finished = record.advance(
            status=MeetingStatus.COMPLETED,
            stage=ProcessingStage.DONE,
            progress=100,
            error=None,
            completed_at=self._clock(),
            metrics={**record.metrics, "stage_timings_s": timings},
        )
        self._repository.save(finished)
        _log.info(
            "pipeline.completed",
            meeting_id=meeting_id,
            attempts=finished.attempts,
            stage_timings_s=timings,
        )
        return finished

    # -- stages ------------------------------------------------------------

    def _run_stages(
        self, record: MeetingRecord, timings: dict[str, float]
    ) -> MeetingRecord:
        record = self._enter(
            record, ProcessingStage.PREPROCESSING, STAGE_PROGRESS[ProcessingStage.PREPROCESSING]
        )
        started = time.perf_counter()
        audio_path = self._ingestion.ensure_preprocessed(record.recording_id)
        timings["preprocessing"] = self._elapsed(started)

        # -- ASR -----------------------------------------------------------
        record = self._enter(
            record, ProcessingStage.ASR, STAGE_PROGRESS[ProcessingStage.ASR]
        )
        started = time.perf_counter()
        segments, asr_metrics, language, asr_warnings = self._transcribe(record)
        timings["asr"] = self._elapsed(started)
        warnings = list(record.warnings) + asr_warnings

        # -- diarization ---------------------------------------------------
        record = self._enter(
            record,
            ProcessingStage.DIARIZATION,
            STAGE_PROGRESS[ProcessingStage.DIARIZATION],
        )
        started = time.perf_counter()
        diarization: DiarizationResult = self._diarize(audio_path)
        timings["diarization"] = self._elapsed(started)
        warnings.extend(diarization.warnings)

        # -- alignment -----------------------------------------------------
        record = self._enter(
            record,
            ProcessingStage.ALIGNMENT,
            STAGE_PROGRESS[ProcessingStage.ALIGNMENT],
        )
        started = time.perf_counter()
        outcome = self._alignment.align_recording(
            record.recording_id, segments, diarization.intervals
        )
        aligned: AlignedTranscript = outcome.transcript
        timings["alignment"] = self._elapsed(started)

        # -- intent --------------------------------------------------------
        record = self._enter(
            record, ProcessingStage.INTENT, STAGE_PROGRESS[ProcessingStage.INTENT]
        )
        started = time.perf_counter()
        annotations, intent_metrics = self._intent.annotate_transcript(
            list(aligned.segments)
        )
        intents = IntentAnnotation.from_annotated_segments(annotations)
        timings["intent"] = self._elapsed(started)

        # -- sentiment (optional: the model stack may not be installed) ----
        record = self._enter(
            record, ProcessingStage.SENTIMENT, STAGE_PROGRESS[ProcessingStage.SENTIMENT]
        )
        started = time.perf_counter()
        sentiment_metrics, sentiment_map, sentiment_warnings = self._sentiment(aligned)
        timings["sentiment"] = self._elapsed(started)
        warnings.extend(sentiment_warnings)

        # -- minutes of meeting -------------------------------------------
        record = self._enter(
            record, ProcessingStage.MOM, STAGE_PROGRESS[ProcessingStage.MOM]
        )
        started = time.perf_counter()
        mom_outcome = self._mom.generate_and_save(
            build_mom_input(
                aligned,
                intents=intents,
                sentiments=sentiment_map,
                meeting_id=record.meeting_id,
                title=record.title or record.filename,
            )
        )
        timings["mom"] = self._elapsed(started)

        # -- persistence ---------------------------------------------------
        record = self._enter(
            record,
            ProcessingStage.PERSISTENCE,
            STAGE_PROGRESS[ProcessingStage.PERSISTENCE],
        )
        started = time.perf_counter()
        speaker_stats = self._speaker_statistics(aligned)
        analysis_payload = {
            "schema_version": 1,
            "meeting_id": record.meeting_id,
            "segments": self._segment_payload(aligned, annotations, sentiment_map),
            "speakers": speaker_stats,
            "sentiment": {
                "timeline": (
                    list(sentiment_metrics.sentiment_timeline.predictions)
                    if sentiment_metrics is not None
                    else []
                ),
                "speaker_engagement": (
                    {
                        speaker_id: engagement.to_dict()
                        for speaker_id, engagement in sentiment_metrics.speaker_engagement.items()
                    }
                    if sentiment_metrics is not None
                    else {}
                ),
                "model_version": (
                    sentiment_metrics.model_version if sentiment_metrics is not None else None
                ),
            },
            "warnings": warnings,
        }
        self._analysis.save(record.recording_id, analysis_payload)

        counts = {
            "speaker_count": len(speaker_stats),
            "decision_count": len(mom_outcome.minutes.decisions),
            "action_item_count": len(mom_outcome.minutes.action_items),
            "discussion_point_count": len(mom_outcome.minutes.discussion_points),
            "question_count": len(mom_outcome.minutes.questions),
        }
        record = record.advance(
            language=language,
            warnings=tuple(warnings),
            metrics={
                "counts": counts,
                "stage_timings_s": timings,
                "transcription": asr_metrics,
                "diarization": {
                    "backend": diarization.backend,
                    "interval_count": len(diarization.intervals),
                },
                "alignment": aligned.metrics.to_dict(),
                "intent": intent_metrics.to_dict(),
                "sentiment": (
                    {
                        "model_version": sentiment_metrics.model_version,
                        "segments_with_sentiment": sentiment_metrics.segments_with_sentiment,
                        "total_segments": sentiment_metrics.total_segments,
                    }
                    if sentiment_metrics is not None
                    else {"available": False}
                ),
                "mom": {
                    "backend": mom_outcome.saved.backend,
                    "location": mom_outcome.saved.location,
                    **counts,
                },
            },
        )
        self._repository.save(record)
        timings["persistence"] = self._elapsed(started)
        return record.advance(
            metrics={**record.metrics, "stage_timings_s": timings}
        )

    # -- helpers -----------------------------------------------------------

    def _diarize(self, audio_path: Path) -> DiarizationResult:
        """Run diarization, degrading to an unlabelled transcript on failure.

        The model is gated and downloaded on first use, so a load can fail for
        reasons outside the application's control (missing token, unaccepted
        terms, unavailable Hub, broken native library). Speaker labels are a
        bonus: the meeting continues with every segment unassigned and the
        reason recorded as a warning.
        """
        try:
            return self._diarizer.diarize(audio_path)
        except Exception as exc:  # noqa: BLE001 - diarization is optional enrichment
            message = (
                "Speaker attribution was skipped because diarization failed "
                f"({type(exc).__name__}: {exc})."
            )
            _log.warning("pipeline.diarization_unavailable", error=message)
            return DiarizationResult(
                intervals=(),
                backend=getattr(self._diarizer, "backend", "unknown"),
                warnings=(message,),
            )

    def _transcribe(
        self, record: MeetingRecord
    ) -> tuple[tuple[TranscriptSegment, ...], dict[str, Any], str | None, list[str]]:
        cached = self._transcripts.get(record.recording_id)
        if cached and cached.get("segments"):
            segments = tuple(
                TranscriptSegment.from_dict(item) for item in cached["segments"]
            )
            language = (cached.get("language") or {}).get("language")
            _log.info(
                "pipeline.asr_reused",
                meeting_id=record.meeting_id,
                segments=len(segments),
            )
            return segments, dict(cached.get("metrics") or {}), language, list(
                cached.get("warnings") or []
            )

        last = {"progress": record.progress}

        def on_progress(event: Any) -> None:
            ratio = float(getattr(event, "ratio", 0.0) or 0.0)
            percent = STAGE_PROGRESS[ProcessingStage.ASR] + int(
                max(0.0, min(1.0, ratio)) * 45
            )
            if percent - last["progress"] >= 5:
                last["progress"] = percent
                self._repository.save(
                    record.advance(stage=ProcessingStage.ASR, progress=percent)
                )

        outcome = self._transcription.transcribe_recording(
            record.recording_id, progress=on_progress
        )
        result = outcome.result
        return (
            tuple(result.segments),
            result.metrics.to_dict(),
            result.language.language,
            list(result.warnings),
        )

    def _sentiment(
        self, aligned: AlignedTranscript
    ) -> tuple[SentimentMetrics | None, dict[str, str], list[str]]:
        segments = [
            SentimentSegment(
                segment_id=str(segment.segment_id),
                duration_ms=max(0, _ms(segment.end_time) - _ms(segment.start_time)),
                start_ms=_ms(segment.start_time),
                end_ms=_ms(segment.end_time),
                speaker_id=segment.speaker_id or "unknown",
                speaker_name=segment.speaker_label,
                text=segment.text,
            )
            for segment in aligned.segments
            if segment.text.strip()
        ]
        if not segments:
            return None, {}, ["No transcript text was available for sentiment analysis."]

        try:
            metrics = self._sentiment_analyzer(segments)
        except SentimentServiceError as exc:
            _log.warning(
                "pipeline.sentiment_unavailable",
                error=f"{type(exc).__name__}: {exc}",
            )
            return None, {}, [f"Sentiment analysis was skipped: {exc}"]

        mapping: dict[str, str] = {}
        by_time = {
            (item.get("start_ms"), item.get("end_ms")): str(item.get("sentiment"))
            for item in metrics.sentiment_timeline.predictions
        }
        for segment in segments:
            sentiment = by_time.get((segment.start_ms, segment.end_ms))
            if sentiment:
                mapping[segment.segment_id] = sentiment
        return metrics, mapping, []

    @staticmethod
    def _speaker_statistics(aligned: AlignedTranscript) -> list[dict[str, Any]]:
        totals: dict[str, dict[str, Any]] = {}
        for segment in aligned.segments:
            if not segment.speaker_id:
                continue
            entry = totals.setdefault(
                segment.speaker_id,
                {
                    "speaker_id": segment.speaker_id,
                    "speaker_name": segment.speaker_label,
                    "segment_count": 0,
                    "speaking_time_s": 0.0,
                },
            )
            entry["segment_count"] += 1
            entry["speaking_time_s"] += max(0.0, segment.end_time - segment.start_time)

        total_time = sum(entry["speaking_time_s"] for entry in totals.values())
        stats = []
        for entry in totals.values():
            entry["speaking_time_s"] = round(entry["speaking_time_s"], 3)
            entry["share_percent"] = (
                round(entry["speaking_time_s"] / total_time * 100, 2)
                if total_time
                else 0.0
            )
            stats.append(entry)
        stats.sort(key=lambda item: item["speaking_time_s"], reverse=True)
        return stats

    @staticmethod
    def _segment_payload(
        aligned: AlignedTranscript,
        annotations: Sequence[Any],
        sentiment_map: dict[str, str],
    ) -> list[dict[str, Any]]:
        by_id = {
            str(annotation.segment.segment_id): annotation
            for annotation in annotations
            if getattr(annotation.segment, "segment_id", None) is not None
        }
        payload: list[dict[str, Any]] = []
        for index, segment in enumerate(aligned.segments):
            segment_id = (
                str(segment.segment_id)
                if segment.segment_id is not None
                else f"segment-{index}"
            )
            annotation = by_id.get(segment_id)
            payload.append(
                {
                    "segment_id": segment_id,
                    "start_time": segment.start_time,
                    "end_time": segment.end_time,
                    "text": segment.text,
                    "speaker_id": segment.speaker_id,
                    "speaker_label": segment.speaker_label,
                    "confidence": segment.confidence,
                    "intent_label": (
                        annotation.intent_label if annotation is not None else None
                    ),
                    "intent_confidence": (
                        annotation.intent_confidence if annotation is not None else None
                    ),
                    "sentiment": sentiment_map.get(segment_id),
                }
            )
        return payload

    def _enter(
        self, record: MeetingRecord, stage: ProcessingStage, progress: int
    ) -> MeetingRecord:
        updated = record.advance(
            status=MeetingStatus.PROCESSING, stage=stage, progress=progress
        )
        self._repository.save(updated)
        return updated

    def _fail(
        self, record: MeetingRecord, exc: Exception, timings: dict[str, float]
    ) -> MeetingRecord:
        message = f"{type(exc).__name__}: {exc}"
        # ``record`` is the locally advanced copy; the repository holds the
        # stage that actually failed (this may be any stage, not the claim's).
        current = self._repository.get(record.meeting_id) or record
        failed = current.advance(
            status=MeetingStatus.FAILED,
            error=message,
            metrics={**record.metrics, "stage_timings_s": timings},
        )
        self._repository.save(failed)
        _log.error(
            "pipeline.failed",
            meeting_id=record.meeting_id,
            stage=failed.stage.value,
            attempts=failed.attempts,
            error=message,
        )
        if _is_retryable(exc) and failed.attempts < self._settings.job_max_attempts:
            raise PipelineRetryableError(message) from exc
        return failed

    def _elapsed(self, started: float) -> float:
        return round(time.perf_counter() - started, 4)

