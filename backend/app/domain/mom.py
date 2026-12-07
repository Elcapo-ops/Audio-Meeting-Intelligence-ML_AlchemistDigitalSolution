"""Inputs and configuration for minutes-of-meeting generation.

The generator consumes only the outputs of the upstream modules: the aligned
transcript supplies text, timestamps and speaker labels, the intent service
supplies one label per segment and the sentiment service supplies one sentiment
per segment. Missing annotations stay ``None`` - nothing is inferred from the
text except what the text itself states (a first-person commitment, a deadline
phrase).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from app.domain.alignment import AlignedTranscript
from app.domain.intent import IntentLabel
from app.domain.sentiment import SentimentClass

#: Version of the generated document, bumped when the schema changes shape.
MOM_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class IntentAnnotation:
    """The intent label of one transcript segment, keyed by its segment id."""

    segment_id: str
    label: IntentLabel
    confidence: float | None = None

    @classmethod
    def from_annotated_segment(cls, annotated: Any) -> IntentAnnotation:
        """Adapt one ``IntentAnnotatedSegment`` from the intent service."""
        segment_id = getattr(annotated.segment, "segment_id", None)
        if segment_id is None:
            raise ValueError(
                "intent annotations need a segment id; the source segment has none"
            )
        return cls(
            segment_id=str(segment_id),
            label=IntentLabel.parse(annotated.intent_label),
            confidence=annotated.intent_confidence,
        )

    @classmethod
    def from_annotated_segments(
        cls, annotated: Iterable[Any]
    ) -> dict[str, IntentAnnotation]:
        """Adapt many annotations, skipping segments without an id."""
        annotations: dict[str, IntentAnnotation] = {}
        for item in annotated:
            if getattr(item.segment, "segment_id", None) is None:
                continue
            annotation = cls.from_annotated_segment(item)
            annotations[annotation.segment_id] = annotation
        return annotations


@dataclass(frozen=True, slots=True)
class MomSegment:
    """One transcript segment with every upstream annotation attached.

    ``segment_id`` is the reference used by every item in the generated
    document. It is the ASR/diarization segment id when one exists and a stable
    positional fallback (``segment-3``) otherwise.
    """

    segment_id: str
    text: str
    speaker: str | None = None
    start_time: float | None = None
    end_time: float | None = None
    intent_label: IntentLabel | None = None
    intent_confidence: float | None = None
    sentiment: SentimentClass | None = None


@dataclass(frozen=True, slots=True)
class MomInput:
    """Everything the generator is allowed to read."""

    segments: tuple[MomSegment, ...]
    meeting_id: str | None = None
    title: str | None = None


@dataclass(frozen=True, slots=True)
class MomConfig:
    """Generation parameters.

    The defaults keep the document extractive: every sentence is copied from a
    transcript segment, so it can be traced back by segment id. Abstractive
    summarisation is opt-in and needs an injected summarizer.
    """

    max_chunk_chars: int = 6000
    max_summary_sentences: int = 4
    max_discussion_points: int = 12
    max_decisions: int = 25
    max_action_items: int = 25
    max_follow_ups: int = 8
    max_questions: int = 25
    max_unresolved_issues: int = 15
    # A discussion point needs at least this many content tokens to be useful.
    min_discussion_tokens: int = 3
    # Two utterances are considered duplicates at or above this token overlap.
    dedupe_similarity: float = 0.8
    # Content tokens a later decision/action must share to count as a resolution.
    resolution_overlap_tokens: int = 2
    abstractive: bool = False
    abstractive_max_chars: int = 1200

    def __post_init__(self) -> None:
        if self.max_chunk_chars < 200:
            raise ValueError("max_chunk_chars must be at least 200")
        for name in (
            "max_summary_sentences",
            "max_discussion_points",
            "max_decisions",
            "max_action_items",
            "max_follow_ups",
            "max_questions",
            "max_unresolved_issues",
            "abstractive_max_chars",
        ):
            if getattr(self, name) < 1:
                raise ValueError(f"{name} must be at least 1")
        if not 0.0 < self.dedupe_similarity <= 1.0:
            raise ValueError("dedupe_similarity must be in (0, 1]")
        if self.resolution_overlap_tokens < 1:
            raise ValueError("resolution_overlap_tokens must be at least 1")
        if self.min_discussion_tokens < 1:
            raise ValueError("min_discussion_tokens must be at least 1")


def build_mom_input(
    aligned: AlignedTranscript,
    *,
    intents: Mapping[str, IntentAnnotation] | None = None,
    sentiments: Mapping[str, str | SentimentClass] | None = None,
    meeting_id: str | None = None,
    title: str | None = None,
) -> MomInput:
    """Join an aligned transcript with intent and sentiment annotations.

    Annotations are looked up by ``segment_id``; a segment keeps ``None`` for a
    label the upstream modules did not produce (the intent model may not have
    been run, or sentiment may have skipped an empty segment).
    """
    intents = intents or {}
    sentiments = sentiments or {}
    segments: list[MomSegment] = []
    for index, aligned_segment in enumerate(aligned.segments):
        segment_id = (
            str(aligned_segment.segment_id)
            if aligned_segment.segment_id is not None
            else f"segment-{index}"
        )
        intent = intents.get(segment_id)
        sentiment = sentiments.get(segment_id)
        segments.append(
            MomSegment(
                segment_id=segment_id,
                text=aligned_segment.text,
                speaker=aligned_segment.speaker_label,
                start_time=aligned_segment.start_time,
                end_time=aligned_segment.end_time,
                intent_label=intent.label if intent is not None else None,
                intent_confidence=intent.confidence if intent is not None else None,
                sentiment=(
                    SentimentClass.parse(sentiment) if sentiment is not None else None
                ),
            )
        )
    return MomInput(
        segments=tuple(segments),
        meeting_id=meeting_id or aligned.recording_id,
        title=title,
    )
