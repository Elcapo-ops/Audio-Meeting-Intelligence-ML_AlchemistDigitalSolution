"""Meeting processing domain model.

A meeting is one uploaded recording plus the state of the pipeline that turns it
into minutes. The record is stored by :mod:`app.repositories.meetings` and is the
single source of truth for ``GET /status``: stage, progress, attempt count and the
last error all live here, so a crashed or restarted worker never loses track of
where a job stopped.

The pipeline stages are deliberately an ordered enum: the worker walks them in
order, and progress is derived from that order rather than from free-form
percentages reported by models.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from app.domain.serialization import to_jsonable

MEETING_SCHEMA_VERSION = 1

MEETING_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

class MeetingStatus(StrEnum):
    PENDING = "pending"
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class ProcessingStage(StrEnum):
    UPLOADED = "uploaded"
    PREPROCESSING = "preprocessing"
    ASR = "asr"
    DIARIZATION = "diarization"
    ALIGNMENT = "alignment"
    INTENT = "intent"
    SENTIMENT = "sentiment"
    MOM = "mom"
    PERSISTENCE = "persistence"
    DONE = "done"


STAGE_ORDER: tuple[ProcessingStage, ...] = (
    ProcessingStage.UPLOADED,
    ProcessingStage.PREPROCESSING,
    ProcessingStage.ASR,
    ProcessingStage.DIARIZATION,
    ProcessingStage.ALIGNMENT,
    ProcessingStage.INTENT,
    ProcessingStage.SENTIMENT,
    ProcessingStage.MOM,
    ProcessingStage.PERSISTENCE,
    ProcessingStage.DONE,
)

#: Overall progress (0-100) reached when a stage starts. The worker only moves
#: the number forward, so a late progress callback can never rewind the bar.
STAGE_PROGRESS: dict[ProcessingStage, int] = {
    ProcessingStage.UPLOADED: 0,
    ProcessingStage.PREPROCESSING: 2,
    ProcessingStage.ASR: 10,
    ProcessingStage.DIARIZATION: 60,
    ProcessingStage.ALIGNMENT: 68,
    ProcessingStage.INTENT: 76,
    ProcessingStage.SENTIMENT: 85,
    ProcessingStage.MOM: 92,
    ProcessingStage.PERSISTENCE: 97,
    ProcessingStage.DONE: 100,
}

ACTIVE_STATUSES = frozenset(
    {MeetingStatus.PENDING, MeetingStatus.QUEUED, MeetingStatus.PROCESSING}
)


def validate_meeting_id(meeting_id: str) -> str:
    """Reject ids that could escape a storage root or a URL path."""
    if not MEETING_ID_PATTERN.match(meeting_id):
        raise ValueError(
            "meeting_id must be 1-64 characters of letters, digits, '-' or '_'."
        )
    return meeting_id


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class MeetingRecord:
    """Everything known about one meeting while it is processed."""

    meeting_id: str
    recording_id: str
    filename: str
    sha256: str
    size_bytes: int
    status: MeetingStatus = MeetingStatus.PENDING
    stage: ProcessingStage = ProcessingStage.UPLOADED
    progress: int = 0
    job_id: str | None = None
    attempts: int = 0
    error: str | None = None
    title: str | None = None
    description: str | None = None
    duration_s: float | None = None
    language: str | None = None
    storage_backend: str = "local"
    audio_object_key: str | None = None
    warnings: tuple[str, ...] = ()
    metrics: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=_utcnow)
    updated_at: datetime = field(default_factory=_utcnow)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    schema_version: int = MEETING_SCHEMA_VERSION

    def __post_init__(self) -> None:
        validate_meeting_id(self.meeting_id)
        if not 0 <= self.progress <= 100:
            raise ValueError("progress must be between 0 and 100")
        if self.attempts < 0:
            raise ValueError("attempts must not be negative")

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_STATUSES

    def advance(
        self,
        *,
        status: MeetingStatus | None = None,
        stage: ProcessingStage | None = None,
        progress: int | None = None,
        **changes: Any,
    ) -> MeetingRecord:
        """Return a copy with new state; progress never moves backwards."""
        now = _utcnow()
        new_progress = self.progress if progress is None else max(self.progress, progress)
        return replace(
            self,
            status=status or self.status,
            stage=stage or self.stage,
            progress=new_progress,
            updated_at=now,
            **changes,
        )

    def to_dict(self) -> dict[str, Any]:
        return to_jsonable(
            {
                "schema_version": self.schema_version,
                "meeting_id": self.meeting_id,
                "recording_id": self.recording_id,
                "filename": self.filename,
                "sha256": self.sha256,
                "size_bytes": self.size_bytes,
                "status": self.status.value,
                "stage": self.stage.value,
                "progress": self.progress,
                "job_id": self.job_id,
                "attempts": self.attempts,
                "error": self.error,
                "title": self.title,
                "description": self.description,
                "duration_s": self.duration_s,
                "language": self.language,
                "storage_backend": self.storage_backend,
                "audio_object_key": self.audio_object_key,
                "warnings": list(self.warnings),
                "metrics": self.metrics,
                "created_at": self.created_at.isoformat(),
                "updated_at": self.updated_at.isoformat(),
                "started_at": self.started_at.isoformat() if self.started_at else None,
                "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            }
        )

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> MeetingRecord:
        def _dt(value: Any) -> datetime | None:
            if not value:
                return None
            return datetime.fromisoformat(str(value).replace("Z", "+00:00"))

        return cls(
            meeting_id=str(payload["meeting_id"]),
            recording_id=str(payload["recording_id"]),
            filename=str(payload.get("filename") or ""),
            sha256=str(payload.get("sha256") or ""),
            size_bytes=int(payload.get("size_bytes") or 0),
            status=MeetingStatus(str(payload.get("status") or "pending")),
            stage=ProcessingStage(str(payload.get("stage") or "uploaded")),
            progress=int(payload.get("progress") or 0),
            job_id=payload.get("job_id"),
            attempts=int(payload.get("attempts") or 0),
            error=payload.get("error"),
            title=payload.get("title"),
            description=payload.get("description"),
            duration_s=payload.get("duration_s"),
            language=payload.get("language"),
            storage_backend=str(payload.get("storage_backend") or "local"),
            audio_object_key=payload.get("audio_object_key"),
            warnings=tuple(payload.get("warnings") or ()),
            metrics=dict(payload.get("metrics") or {}),
            created_at=_dt(payload.get("created_at")) or _utcnow(),
            updated_at=_dt(payload.get("updated_at")) or _utcnow(),
            started_at=_dt(payload.get("started_at")),
            completed_at=_dt(payload.get("completed_at")),
            schema_version=int(payload.get("schema_version") or MEETING_SCHEMA_VERSION),
        )
