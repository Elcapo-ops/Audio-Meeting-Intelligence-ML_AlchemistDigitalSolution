"""Use cases for uploading, browsing, inspecting and deleting meetings.

The HTTP layer only parses inputs and calls this service. Everything expensive
that can be deferred (ASR, diarization, NLP, MoM generation) happens in the
worker; the upload request only validates the file, mirrors it to object storage
and queues a job.
"""

from __future__ import annotations

import hashlib
import mimetypes
import shutil
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    DependencyUnavailableError,
    InvalidInputError,
    NotFoundError,
)
from app.domain.meeting import MeetingRecord, MeetingStatus, validate_meeting_id
from app.ml.errors import AudioProcessingError
from app.repositories.analysis import AnalysisRepository, LocalAnalysisRepository
from app.repositories.meetings import (
    MeetingRepository,
    SortField,
    SortOrder,
    resolve_meeting_repository,
)
from app.repositories.minutes import (
    MinutesPersistenceError,
    MinutesRepository,
    resolve_minutes_repository,
)
from app.schemas.meetings import (
    AnalyzeResponse,
    MeetingDetailResponse,
    MeetingListItem,
    MeetingListResponse,
    MeetingStatusResponse,
    MeetingSummary,
    ProcessingMetrics,
    SentimentPoint,
    SentimentSummary,
    SpeakerStatistics,
    TranscriptSegmentOut,
)
from app.schemas.mom import MinutesOfMeeting
from app.services.ingestion import SUPPORTED_EXTENSIONS, AudioIngestionService, IngestionResult
from app.services.jobs import JobRunner, resolve_job_runner
from app.storage.originals import validate_recording_id
from app.storage.supabase_storage import AudioStorage, AudioStorageError, resolve_audio_storage

_log = structlog.get_logger("app.services.meetings")

MAX_PAGE_SIZE = 100


@dataclass(frozen=True, slots=True)
class AnalyzeOutcome:
    """A queued upload (or the active duplicate that already covers it)."""

    meeting: MeetingRecord
    job_id: str
    duplicate: bool

    def response(self) -> AnalyzeResponse:
        return AnalyzeResponse(
            meeting_id=self.meeting.meeting_id,
            job_id=self.job_id,
            status=self.meeting.status,
            duplicate=self.duplicate,
        )


class MeetingService:
    """Meeting lifecycle: upload -> queue -> inspect -> delete."""

    def __init__(
        self,
        *,
        settings: Settings,
        repository: MeetingRepository,
        ingestion: AudioIngestionService,
        jobs: JobRunner,
        analysis: AnalysisRepository,
        minutes: MinutesRepository,
        storage: AudioStorage | None = None,
        clock: Any | None = None,
    ) -> None:
        self._settings = settings
        self._repository = repository
        self._ingestion = ingestion
        self._jobs = jobs
        self._analysis = analysis
        self._minutes = minutes
        self._storage = storage
        self._clock = clock or (lambda: datetime.now(UTC))

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        repository: MeetingRepository | None = None,
        jobs: JobRunner | None = None,
        ingestion: AudioIngestionService | None = None,
        analysis: AnalysisRepository | None = None,
        minutes: MinutesRepository | None = None,
        storage: AudioStorage | None = None,
        **kwargs: Any,
    ) -> MeetingService:
        return cls(
            settings=settings,
            repository=repository or resolve_meeting_repository(settings),
            ingestion=ingestion or AudioIngestionService(settings),
            jobs=jobs or resolve_job_runner(settings),
            analysis=analysis or LocalAnalysisRepository(settings.recordings_dir),
            minutes=minutes
            or resolve_minutes_repository(
                settings, recordings_root=settings.recordings_dir
            ),
            storage=storage if storage is not None else resolve_audio_storage(settings),
            **kwargs,
        )

    # -- upload ------------------------------------------------------------

    def analyze_upload(
        self,
        *,
        data: bytes,
        filename: str,
        declared_mime_type: str | None = None,
        title: str | None = None,
        description: str | None = None,
    ) -> AnalyzeOutcome:
        """Validate, store, dedupe and enqueue one uploaded recording."""
        safe_name = Path(filename or "").name.strip()
        if not safe_name:
            raise InvalidInputError("The uploaded file needs a filename.")

        if not data:
            raise InvalidInputError("The uploaded file is empty (0 bytes).")

        max_bytes = self._settings.max_upload_mb * 1024 * 1024
        if len(data) > max_bytes:
            raise InvalidInputError(
                f"The uploaded file is larger than the {self._settings.max_upload_mb} MB limit.",
                details={"limit_mb": self._settings.max_upload_mb},
            )

        extension = Path(safe_name).suffix.lower()
        if extension not in SUPPORTED_EXTENSIONS:
            raise InvalidInputError(
                f"Unsupported file type {extension or '(none)'!r}. "
                f"Supported formats: {', '.join(SUPPORTED_EXTENSIONS)}.",
                details={"supported_extensions": list(SUPPORTED_EXTENSIONS)},
            )

        sha256 = hashlib.sha256(data).hexdigest()
        duplicate = self._repository.find_active_by_sha256(sha256)
        if duplicate is not None:
            _log.info(
                "meeting.upload_duplicate",
                meeting_id=duplicate.meeting_id,
                sha256=sha256,
                status=duplicate.status.value,
            )
            return AnalyzeOutcome(
                meeting=duplicate, job_id=duplicate.job_id or "", duplicate=True
            )

        meeting_id = uuid.uuid4().hex
        try:
            ingested = self._ingestion.ingest_bytes(
                data,
                filename=safe_name,
                declared_mime_type=declared_mime_type,
                recording_id=meeting_id,
            )
        except AudioProcessingError as exc:
            # Preprocessing can fail after the original was written; keep the
            # store clean so a rejected upload leaves nothing behind.
            self._remove_recording_files(meeting_id)
            raise InvalidInputError(str(exc)) from exc

        audio_object_key: str | None = None
        storage_backend = "local"
        if self._storage is not None:
            key = self._storage.object_key(meeting_id, extension)
            try:
                audio_object_key = self._storage.upload(ingested.original_path, key)
                storage_backend = "supabase"
            except AudioStorageError as exc:
                # Do not leave a half-created meeting behind.
                self._remove_recording_files(meeting_id)
                raise DependencyUnavailableError(
                    "The uploaded audio could not be stored.", details={"detail": str(exc)}
                ) from exc

        record = MeetingRecord(
            meeting_id=meeting_id,
            recording_id=meeting_id,
            filename=safe_name,
            sha256=sha256,
            size_bytes=len(data),
            status=MeetingStatus.QUEUED,
            title=(title or "").strip() or None,
            description=(description or "").strip() or None,
            duration_s=self._duration_of(ingested),
            storage_backend=storage_backend,
            audio_object_key=audio_object_key,
            warnings=tuple(ingested.preprocessed.warnings),
            created_at=self._clock(),
            updated_at=self._clock(),
        )
        # Persist before enqueueing: the worker may start immediately.
        self._repository.save(record)

        try:
            job_id = self._jobs.submit(meeting_id)
        except Exception as exc:
            failed = record.advance(
                status=MeetingStatus.FAILED,
                error=f"Could not enqueue processing: {type(exc).__name__}: {exc}",
            )
            self._repository.save(failed)
            raise DependencyUnavailableError(
                "The processing queue is unavailable.", details={"detail": str(exc)}
            ) from exc

        record = record.advance(job_id=job_id)
        self._repository.save(record)
        _log.info(
            "meeting.queued",
            meeting_id=meeting_id,
            job_id=job_id,
            size_bytes=len(data),
            duration_s=record.duration_s,
            storage_backend=storage_backend,
        )
        return AnalyzeOutcome(meeting=record, job_id=job_id, duplicate=False)

    # -- queries -----------------------------------------------------------

    def get_meeting(self, meeting_id: str) -> MeetingRecord:
        try:
            validate_meeting_id(meeting_id)
        except ValueError as exc:
            raise NotFoundError("Meeting not found.") from exc
        record = self._repository.get(meeting_id)
        if record is None:
            raise NotFoundError("Meeting not found.", details={"meeting_id": meeting_id})
        return record

    def list_meetings(
        self,
        *,
        search: str | None = None,
        statuses: list[MeetingStatus] | None = None,
        sort: SortField = "created_at",
        order: SortOrder = "desc",
        limit: int = 20,
        offset: int = 0,
    ) -> MeetingListResponse:
        limit = max(1, min(limit, MAX_PAGE_SIZE))
        offset = max(0, offset)
        records, total = self._repository.list_meetings(
            search=search,
            statuses=statuses,
            sort=sort,
            order=order,
            limit=limit,
            offset=offset,
        )
        items = [self._list_item(record) for record in records]
        return MeetingListResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
            has_more=offset + len(items) < total,
        )

    def status(self, meeting_id: str) -> MeetingStatusResponse:
        record = self.get_meeting(meeting_id)
        return MeetingStatusResponse(
            meeting_id=record.meeting_id,
            status=record.status,
            stage=record.stage,
            progress=record.progress,
            attempts=record.attempts,
            job_id=record.job_id,
            error=record.error,
            updated_at=record.updated_at,
            started_at=record.started_at,
            completed_at=record.completed_at,
        )

    def audio_source(self, meeting_id: str) -> tuple[Path, str]:
        """Return the stored original recording and its media type.

        The dashboard loads audio through the authenticated API rather than a
        public storage URL, so this is the only supported playback path.
        """
        record = self.get_meeting(meeting_id)
        directory = (
            Path(self._settings.recordings_dir)
            / validate_recording_id(record.recording_id)
        ).resolve()
        originals = sorted(
            path
            for path in directory.glob("original.*")
            if path.suffix.lower() in SUPPORTED_EXTENSIONS
        )
        if not originals:
            raise NotFoundError(
                "The original recording is no longer available.",
                details={"meeting_id": record.meeting_id},
            )

        path = originals[0]
        if path.parent != directory:
            raise NotFoundError("The original recording is no longer available.")
        media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return path, media_type

    def detail(self, meeting_id: str) -> MeetingDetailResponse:
        record = self.get_meeting(meeting_id)
        analysis = self._analysis.get(record.recording_id) or {}
        minutes = self._load_minutes(record.meeting_id)
        transcript_payload = analysis.get("segments") or []
        sentiment_payload = analysis.get("sentiment") or {}
        timeline = [
            SentimentPoint.model_validate(item)
            for item in sentiment_payload.get("timeline") or []
        ]
        counts = Counter(point.sentiment for point in timeline)

        return MeetingDetailResponse(
            meeting=self._summary(record),
            transcript=[
                TranscriptSegmentOut.model_validate(item) for item in transcript_payload
            ],
            speakers=[
                SpeakerStatistics.model_validate(item)
                for item in analysis.get("speakers") or []
            ],
            sentiment=SentimentSummary(
                timeline=timeline,
                counts=dict(counts),
                model_version=sentiment_payload.get("model_version"),
            ),
            overview=minutes.overview if minutes else None,
            summary=minutes.executive_summary if minutes else None,
            decisions=minutes.decisions if minutes else [],
            action_items=minutes.action_items if minutes else [],
            questions=minutes.questions if minutes else [],
            unresolved_issues=minutes.unresolved_issues if minutes else [],
            follow_up_recommendations=(
                minutes.follow_up_recommendations if minutes else []
            ),
            metrics=ProcessingMetrics(
                counts=dict(record.metrics.get("counts") or {}),
                stage_timings_s={
                    key: float(value)
                    for key, value in (record.metrics.get("stage_timings_s") or {}).items()
                },
                transcription=record.metrics.get("transcription"),
                diarization=record.metrics.get("diarization"),
                alignment=record.metrics.get("alignment"),
                intent=record.metrics.get("intent"),
                sentiment=record.metrics.get("sentiment"),
                mom=record.metrics.get("mom"),
                warnings=list(record.warnings),
            ),
        )

    # -- deletion ----------------------------------------------------------

    def delete(self, meeting_id: str) -> None:
        """Delete the record, every derived artifact and the stored audio."""
        record = self.get_meeting(meeting_id)
        if record.status is MeetingStatus.PROCESSING:
            raise ConflictError(
                "A meeting cannot be deleted while it is being processed.",
                details={"status": record.status.value},
            )

        if self._storage is not None and record.audio_object_key:
            try:
                self._storage.delete(record.audio_object_key)
            except AudioStorageError as exc:
                raise DependencyUnavailableError(
                    "The stored audio could not be deleted; the meeting was kept.",
                    details={"detail": str(exc)},
                ) from exc

        try:
            self._minutes.delete(record.meeting_id)
        except MinutesPersistenceError as exc:
            raise DependencyUnavailableError(
                "The minutes of meeting could not be deleted; the meeting was kept.",
                details={"detail": str(exc)},
            ) from exc

        self._remove_recording_files(record.recording_id)
        self._repository.delete(record.meeting_id)
        _log.info(
            "meeting.deleted",
            meeting_id=record.meeting_id,
            storage_backend=record.storage_backend,
        )

    # -- helpers -----------------------------------------------------------

    def _summary(self, record: MeetingRecord) -> MeetingSummary:
        return MeetingSummary(
            meeting_id=record.meeting_id,
            recording_id=record.recording_id,
            filename=record.filename,
            title=record.title,
            description=record.description,
            status=record.status,
            stage=record.stage,
            progress=record.progress,
            duration_seconds=record.duration_s,
            size_bytes=record.size_bytes,
            language=record.language,
            job_id=record.job_id,
            attempts=record.attempts,
            error=record.error,
            storage_backend=record.storage_backend,
            created_at=record.created_at,
            updated_at=record.updated_at,
            started_at=record.started_at,
            completed_at=record.completed_at,
        )

    def _list_item(self, record: MeetingRecord) -> MeetingListItem:
        counts = record.metrics.get("counts") or {}
        return MeetingListItem(
            **self._summary(record).model_dump(),
            speaker_count=int(counts.get("speaker_count") or 0),
            decision_count=int(counts.get("decision_count") or 0),
            action_item_count=int(counts.get("action_item_count") or 0),
        )

    def _load_minutes(self, meeting_id: str) -> MinutesOfMeeting | None:
        payload = self._minutes.get(meeting_id)
        if not payload:
            return None
        try:
            return MinutesOfMeeting.model_validate(payload)
        except ValidationError as exc:
            # A document written by an older schema must not break the endpoint.
            _log.warning(
                "meeting.minutes_invalid",
                meeting_id=meeting_id,
                errors=len(exc.errors()),
            )
            return None

    @staticmethod
    def _duration_of(ingested: IngestionResult) -> float | None:
        duration = getattr(ingested.preprocessed, "duration_s", None)
        return float(duration) if duration is not None else None

    def _remove_recording_files(self, recording_id: str) -> None:
        root = Path(self._settings.recordings_dir).resolve()
        target = (root / validate_recording_id(recording_id)).resolve()
        if target.parent != root:
            _log.error("meeting.delete_path_rejected", recording_id=recording_id)
            return
        shutil.rmtree(target, ignore_errors=True)


def build_meeting_service(settings: Settings) -> MeetingService:
    """Factory used by the application factory."""
    return MeetingService.from_settings(settings)

