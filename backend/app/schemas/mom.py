"""Structured Minutes-of-Meeting contract.

Every generated document is validated against these models before it is
returned or persisted, so a malformed or incomplete section fails loudly
instead of reaching the frontend or Supabase.

Grounding rules encoded in the shape:

* owners and speakers are ``None`` when the transcript did not say who;
* deadlines are ``None`` unless an explicit date phrase was quoted;
* ``confidence`` is the upstream model's confidence, never a made-up number;
* every extracted item carries the ids of the segments it came from;
* suggested follow-ups live in their own list and type, so they can never be
  mistaken for commitments the meeting actually made.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.mom import MOM_SCHEMA_VERSION


class _MomModel(BaseModel):
    """Base class: unknown fields are a contract violation."""

    model_config = ConfigDict(extra="forbid")


class ActionItem(_MomModel):
    """A commitment somebody made (or was given) during the meeting."""

    task: str = Field(min_length=1, description="The commitment, quoted from its segment.")
    owner: str | None = Field(
        default=None,
        description="Speaker label, only when the commitment was first-person.",
    )
    deadline: str | None = Field(
        default=None,
        description="Deadline phrase quoted from the text, or null when none was stated.",
    )
    source_segment_ids: list[str] = Field(
        default_factory=list, description="Transcript segments this item was extracted from."
    )
    confidence: float | None = Field(
        default=None, ge=0.0, le=1.0, description="Intent-model confidence, if available."
    )
    status: Literal["pending"] = Field(
        default="pending", description="A generated action item has not been started yet."
    )


class Decision(_MomModel):
    """A decision or agreement that the meeting actually reached."""

    decision: str = Field(min_length=1, description="The decision, quoted from its segment.")
    speaker: str | None = Field(
        default=None, description="Speaker label of the segment, when attribution exists."
    )
    source_segment_ids: list[str] = Field(default_factory=list)


class DiscussionPoint(_MomModel):
    """One extractively selected discussion point."""

    point: str = Field(min_length=1, description="Sentence quoted from the transcript.")
    speaker: str | None = Field(default=None)
    sentiment: Literal["positive", "neutral", "negative"] | None = Field(
        default=None, description="Upstream sentiment for this segment, when computed."
    )
    source_segment_ids: list[str] = Field(default_factory=list)


class QuestionOrBlocker(_MomModel):
    """A QUESTION_BLOCKER segment, split into the two ways it can appear."""

    text: str = Field(min_length=1, description="Sentence quoted from the transcript.")
    kind: Literal["question", "blocker"] = Field(
        description="'question' for an interrogative, 'blocker' for a stated obstacle."
    )
    speaker: str | None = Field(default=None)
    source_segment_ids: list[str] = Field(default_factory=list)


class UnresolvedIssue(_MomModel):
    """A question or blocker with no matching decision or action in the meeting."""

    issue: str = Field(min_length=1, description="Sentence quoted from the transcript.")
    speaker: str | None = Field(default=None)
    source_segment_ids: list[str] = Field(default_factory=list)


class FollowUpRecommendation(_MomModel):
    """A hedged suggestion from the discussion, deliberately *not* a commitment."""

    recommendation: str = Field(min_length=1, description="Sentence quoted from the transcript.")
    kind: Literal["suggestion"] = Field(
        default="suggestion", description="Marks this as a suggestion, never a commitment."
    )
    speaker: str | None = Field(default=None)
    source_segment_ids: list[str] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class ExecutiveSummary(_MomModel):
    """Short overview of the meeting, grounded in the transcript."""

    text: str = Field(min_length=1)
    method: Literal["extractive", "abstractive"] = Field(
        description="Whether the sentences were selected or rewritten by a summarizer."
    )
    source_segment_ids: list[str] = Field(
        default_factory=list, description="Every segment the summary draws on."
    )


class SentimentBreakdown(_MomModel):
    """Counts of upstream sentiment labels across the analysed segments."""

    positive: int = Field(default=0, ge=0)
    neutral: int = Field(default=0, ge=0)
    negative: int = Field(default=0, ge=0)
    analysed_segments: int = Field(default=0, ge=0)


class MeetingOverview(_MomModel):
    """Factual meeting metadata; unknown values are null, never guessed."""

    meeting_id: str | None = Field(default=None)
    title: str | None = Field(default=None)
    duration_seconds: float | None = Field(
        default=None, description="Derived from segment timestamps; null without timestamps."
    )
    participant_count: int = Field(default=0, ge=0)
    participants: list[str] = Field(default_factory=list)
    segment_count: int = Field(default=0, ge=0)
    decision_count: int = Field(default=0, ge=0)
    action_item_count: int = Field(default=0, ge=0)
    question_count: int = Field(default=0, ge=0)
    unresolved_issue_count: int = Field(default=0, ge=0)
    sentiment: SentimentBreakdown | None = Field(default=None)


class SourceCoverage(_MomModel):
    """What the generator could read, for auditing the output."""

    segment_count: int = Field(default=0, ge=0)
    intent_annotated_segments: int = Field(default=0, ge=0)
    sentiment_annotated_segments: int = Field(default=0, ge=0)
    chunk_count: int = Field(default=1, ge=1)
    abstractive_used: bool = Field(default=False)


class MinutesOfMeeting(_MomModel):
    """The complete document persisted for one meeting."""

    schema_version: int = Field(default=MOM_SCHEMA_VERSION, ge=1)
    meeting_id: str | None = Field(default=None)
    generated_at: datetime
    overview: MeetingOverview
    executive_summary: ExecutiveSummary
    discussion_points: list[DiscussionPoint] = Field(default_factory=list)
    decisions: list[Decision] = Field(default_factory=list)
    action_items: list[ActionItem] = Field(default_factory=list)
    questions: list[QuestionOrBlocker] = Field(default_factory=list)
    unresolved_issues: list[UnresolvedIssue] = Field(default_factory=list)
    follow_up_recommendations: list[FollowUpRecommendation] = Field(default_factory=list)
    coverage: SourceCoverage = Field(default_factory=SourceCoverage)
    warnings: list[str] = Field(
        default_factory=list, description="Generation notes, e.g. rejected abstractive output."
    )


def validate_minutes(payload: Mapping[str, Any]) -> MinutesOfMeeting:
    """Validate a plain mapping and return the typed document.

    Raises ``pydantic.ValidationError`` when a section is missing, a count is
    impossible or an unknown field appears.
    """
    return MinutesOfMeeting.model_validate(dict(payload))
