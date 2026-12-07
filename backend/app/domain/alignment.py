"""Aligned transcript domain model.

Attribution is evidence-based, never invented: a segment only receives a speaker
when the diarization intervals cover enough of it and one speaker clearly wins.
Unassigned and unknown attributions are explicit, and the ASR text/timestamps are
copied through unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.domain.serialization import to_jsonable

ALIGNMENT_SCHEMA_VERSION = 1

# Why a segment or word has no speaker.
REASON_INSUFFICIENT_OVERLAP = "insufficient_overlap"
REASON_AMBIGUOUS = "ambiguous"
REASON_UNKNOWN_SPEAKER = "unknown_speaker"

# How the attribution was obtained.
ATTRIBUTION_WORD = "word"
ATTRIBUTION_SEGMENT = "segment"
ATTRIBUTION_NONE = "unassigned"


@dataclass(frozen=True, slots=True)
class AlignmentOptions:
    """Thresholds that decide when there is enough evidence to attribute."""

    min_coverage: float = 0.5
    ambiguity_margin: float = 0.15
    word_min_coverage: float = 0.25
    use_words: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "min_coverage": self.min_coverage,
            "ambiguity_margin": self.ambiguity_margin,
            "word_min_coverage": self.word_min_coverage,
            "use_words": self.use_words,
        }


@dataclass(frozen=True, slots=True)
class OverlapInfo:
    """Overlapping-speech metadata for one aligned span."""

    has_overlap: bool
    speaker_ids: tuple[str, ...]
    overlap_time_s: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "has_overlap": self.has_overlap,
            "speaker_ids": list(self.speaker_ids),
            "overlap_time_s": self.overlap_time_s,
        }


@dataclass(frozen=True, slots=True)
class AlignedWord:
    start_time: float
    end_time: float
    text: str
    speaker_id: str | None
    speaker_label: str | None
    confidence: float | None
    attribution: str
    unassigned_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "start_time": self.start_time,
            "end_time": self.end_time,
            "text": self.text,
            "speaker_id": self.speaker_id,
            "speaker_label": self.speaker_label,
            "confidence": self.confidence,
            "attribution": self.attribution,
            "unassigned_reason": self.unassigned_reason,
        }


@dataclass(frozen=True, slots=True)
class AlignedSegment:
    start_time: float
    end_time: float
    text: str
    speaker_id: str | None
    speaker_label: str | None
    confidence: float | None
    attribution: str
    unassigned_reason: str | None
    asr_confidence: float | None
    overlap: OverlapInfo
    segment_id: int | None = None
    words: tuple[AlignedWord, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.segment_id,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "text": self.text,
            "speaker_id": self.speaker_id,
            "speaker_label": self.speaker_label,
            "confidence": self.confidence,
            "attribution": self.attribution,
            "unassigned_reason": self.unassigned_reason,
            "asr_confidence": self.asr_confidence,
            "overlap": self.overlap.to_dict(),
            "words": [word.to_dict() for word in self.words],
        }


@dataclass(frozen=True, slots=True)
class SpeakerSummary:
    speaker_id: str
    speaker_label: str
    segment_count: int
    speaking_time_s: float
    word_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "speaker_id": self.speaker_id,
            "speaker_label": self.speaker_label,
            "segment_count": self.segment_count,
            "speaking_time_s": self.speaking_time_s,
            "word_count": self.word_count,
        }


@dataclass(frozen=True, slots=True)
class AlignmentMetrics:
    alignment_time_s: float
    segment_count: int
    aligned_segment_count: int
    unassigned_segment_count: int
    ambiguous_segment_count: int
    unknown_segment_count: int
    word_count: int
    speaker_count: int
    interval_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "alignment_time_s": self.alignment_time_s,
            "segment_count": self.segment_count,
            "aligned_segment_count": self.aligned_segment_count,
            "unassigned_segment_count": self.unassigned_segment_count,
            "ambiguous_segment_count": self.ambiguous_segment_count,
            "unknown_segment_count": self.unknown_segment_count,
            "word_count": self.word_count,
            "speaker_count": self.speaker_count,
            "interval_count": self.interval_count,
        }


@dataclass(frozen=True, slots=True)
class AlignedTranscript:
    segments: tuple[AlignedSegment, ...]
    speakers: tuple[SpeakerSummary, ...]
    metrics: AlignmentMetrics
    options: AlignmentOptions
    recording_id: str | None = None
    schema_version: int = ALIGNMENT_SCHEMA_VERSION

    @property
    def text(self) -> str:
        return " ".join(segment.text.strip() for segment in self.segments).strip()

    def to_dict(self) -> dict[str, Any]:
        return to_jsonable(
            {
                "schema_version": self.schema_version,
                "recording_id": self.recording_id,
                "text": self.text,
                "options": self.options.to_dict(),
                "metrics": self.metrics.to_dict(),
                "speakers": [speaker.to_dict() for speaker in self.speakers],
                "segments": [segment.to_dict() for segment in self.segments],
            }
        )
