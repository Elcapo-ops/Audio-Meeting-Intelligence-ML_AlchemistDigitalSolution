"""Request and response DTOs for the meetings API.

Everything the API accepts or returns is validated here. Response models keep
``extra="forbid"`` so a typo in a service payload fails tests instead of silently
disappearing from the JSON.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.domain.meeting import MeetingStatus, ProcessingStage
from app.schemas.mom import (
    ActionItem,
    Decision,
    ExecutiveSummary,
    FollowUpRecommendation,
    MeetingOverview,
    QuestionOrBlocker,
    UnresolvedIssue,
)


class MeetingSummary(BaseModel):
    """Metadata shared by list, detail and status responses."""

    model_config = ConfigDict(extra="forbid")

    meeting_id: str
    recording_id: str
    filename: str
    title: str | None = None
    description: str | None = None
    status: MeetingStatus
    stage: ProcessingStage
    progress: int = Field(ge=0, le=100)
    duration_seconds: float | None = None
    size_bytes: int = Field(ge=0)
    language: str | None = None
    job_id: str | None = None
    attempts: int = Field(ge=0)
    error: str | None = None
    storage_backend: str
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class MeetingListItem(MeetingSummary):
    """One row of ``GET /api/meetings``."""

    speaker_count: int = 0
    decision_count: int = 0
    action_item_count: int = 0


class MeetingListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[MeetingListItem]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
    has_more: bool


class AnalyzeResponse(BaseModel):
    """202 body for an accepted upload."""

    model_config = ConfigDict(extra="forbid")

    meeting_id: str
    job_id: str
    status: MeetingStatus
    duplicate: bool = Field(
        default=False,
        description="True when identical audio is already pending/queued/processing.",
    )


class MeetingStatusResponse(BaseModel):
    """Current stage and progress for one meeting."""

    model_config = ConfigDict(extra="forbid")

    meeting_id: str
    status: MeetingStatus
    stage: ProcessingStage
    progress: int = Field(ge=0, le=100)
    attempts: int = Field(ge=0)
    job_id: str | None = None
    error: str | None = None
    updated_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class TranscriptSegmentOut(BaseModel):
    """One aligned segment with its upstream annotations."""

    model_config = ConfigDict(extra="forbid")

    segment_id: str
    start_time: float
    end_time: float
    text: str
    speaker_id: str | None = None
    speaker_label: str | None = None
    confidence: float | None = None
    intent_label: str | None = None
    intent_confidence: float | None = None
    sentiment: str | None = None


class SpeakerStatistics(BaseModel):
    """Speaking time per attributed speaker."""

    model_config = ConfigDict(extra="forbid")

    speaker_id: str
    speaker_name: str | None = None
    segment_count: int = Field(ge=0)
    speaking_time_s: float = Field(ge=0)
    share_percent: float = Field(ge=0, le=100)


class SentimentPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_ms: int
    end_ms: int
    speaker_id: str | None = None
    sentiment: str
    confidence: float | None = None


class SentimentSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timeline: list[SentimentPoint] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)
    model_version: str | None = None


class ProcessingMetrics(BaseModel):
    """Measured timings and stage counters persisted by the pipeline."""

    model_config = ConfigDict(extra="forbid")

    counts: dict[str, int] = Field(default_factory=dict)
    stage_timings_s: dict[str, float] = Field(default_factory=dict)
    transcription: dict | None = None
    diarization: dict | None = None
    alignment: dict | None = None
    intent: dict | None = None
    sentiment: dict | None = None
    mom: dict | None = None
    warnings: list[str] = Field(default_factory=list)


class MeetingDetailResponse(BaseModel):
    """Everything the frontend needs to render one processed meeting."""

    model_config = ConfigDict(extra="forbid")

    meeting: MeetingSummary
    transcript: list[TranscriptSegmentOut] = Field(default_factory=list)
    speakers: list[SpeakerStatistics] = Field(default_factory=list)
    sentiment: SentimentSummary = Field(default_factory=SentimentSummary)
    overview: MeetingOverview | None = None
    summary: ExecutiveSummary | None = None
    decisions: list[Decision] = Field(default_factory=list)
    action_items: list[ActionItem] = Field(default_factory=list)
    questions: list[QuestionOrBlocker] = Field(default_factory=list)
    unresolved_issues: list[UnresolvedIssue] = Field(default_factory=list)
    follow_up_recommendations: list[FollowUpRecommendation] = Field(default_factory=list)
    metrics: ProcessingMetrics = Field(default_factory=ProcessingMetrics)


class DeletedMeetingResponse(BaseModel):
    """Body for a hard delete (the endpoint returns 204, this documents it)."""

    model_config = ConfigDict(extra="forbid")

    meeting_id: str
    deleted: bool
