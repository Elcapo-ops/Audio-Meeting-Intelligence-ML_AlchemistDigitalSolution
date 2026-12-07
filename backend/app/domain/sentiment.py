"""Speaker-level sentiment and engagement analysis domain model.

This module provides the domain types and definitions for analyzing sentiment
and engagement from meeting transcripts and speaker turns.

Sentiment is computed per utterance/turn using a pretrained transformer model,
then aggregated by speaker and presented as a timeline.

Display this as an approximate NLP signal, not a verified psychological or
emotional diagnosis. Do not claim that speaking time alone proves engagement.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from enum import Enum
from typing import Any

from app.domain.serialization import to_jsonable


# ---------------------------------------------------------------------------
# Sentiment Classes
# ---------------------------------------------------------------------------


class SentimentClass(str, Enum):
    """Sentiment classification for a speech segment."""

    POSITIVE = "positive"
    NEUTRAL = "neutral"
    NEGATIVE = "negative"

    @classmethod
    def parse(cls, value: str | SentimentClass) -> SentimentClass:
        """Parse a sentiment label from various formats."""
        if isinstance(value, cls):
            return value
        key = str(value).strip().lower()
        # Handle various formats
        key = key.replace("-", " ").replace("_", " ")
        for label in cls:
            if label.value == key or label.name.lower() == key:
                return label
        raise ValueError(
            f"Unknown sentiment class {value!r}; expected one of "
            f"{', '.join(label.value for label in cls)}"
        )


# Label mapping for the HuggingFace sentiment model
# Model: cardiffnlp/twitter-roberta-base-sentiment-latest
# Source: https://huggingface.co/cardiffnlp/twitter-roberta-base-sentiment-latest
MODEL_SENTIMENT_LABEL_MAPPING: dict[str, str] = {
    "LABEL_0": "negative",  # most negative
    "LABEL_1": "neutral",   # neutral/positive leaning
    "LABEL_2": "positive",  # most positive
}

# Also supports the alternative naming from the model's config
MODEL_SENTIMENT_LABEL_MAPPING_ALT: dict[str, SentimentClass] = {
    "0": SentimentClass.NEGATIVE,
    "1": SentimentClass.NEUTRAL,
    "2": SentimentClass.POSITIVE,
}

SENTIMENT_LABELS: tuple[str, ...] = tuple(label.value for label in SentimentClass)


# ---------------------------------------------------------------------------
# Speaker Engagement
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SpeakerEngagement:
    """Aggregated engagement metrics for a single speaker."""

    speaker_id: str
    speaker_name: str
    total_speaking_time_ms: int
    total_talk_time_percent: float
    turn_count: int
    avg_turn_duration_ms: float
    sentiment_distribution: dict[str, int] = field(default_factory=dict)
    sentiment_timeline: list[dict[str, Any]] = field(default_factory=list)

    @property
    def avg_turn_duration(self) -> timedelta:
        """Average turn duration as a timedelta."""
        total_seconds = self.avg_turn_duration_ms / 1000.0
        return timedelta(seconds=total_seconds)

    @property
    def total_speaking_time(self) -> timedelta:
        """Total speaking time as a timedelta."""
        return timedelta(milliseconds=self.total_speaking_time_ms)

    def to_dict(self) -> dict[str, Any]:
        return {
            "speaker_id": self.speaker_id,
            "speaker_name": self.speaker_name,
            "total_speaking_time_ms": self.total_speaking_time_ms,
            "total_talk_time_percent": round(self.total_talk_time_percent, 2),
            "turn_count": self.turn_count,
            "avg_turn_duration_ms": round(self.avg_turn_duration_ms, 2),
            "sentiment_distribution": dict(self.sentiment_distribution),
            "sentiment_timeline": list(self.sentiment_timeline),
        }


@dataclass(frozen=True, slots=True)
class SentimentPrediction:
    """One sentiment prediction for a speech segment."""

    text: str
    prediction: SentimentClass
    confidence: float
    model_version: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "prediction": self.prediction.value,
            "confidence": round(float(self.confidence), 4),
            "model_version": self.model_version,
        }


# ---------------------------------------------------------------------------
# Turn and Segment Models
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SpeakerTurn:
    """A speaker's turn in the transcript."""

    speaker_id: str
    speaker_name: str | None
    start_ms: int
    end_ms: int
    text: str

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms

    @property
    def start_time(self) -> timedelta:
        return timedelta(milliseconds=self.start_ms)

    @property
    def end_time(self) -> timedelta:
        return timedelta(milliseconds=self.end_ms)

    def to_dict(self) -> dict[str, Any]:
        return {
            "speaker_id": self.speaker_id,
            "speaker_name": self.speaker_name,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "text": self.text,
        }


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    """A single transcript segment/utterance with speaker info."""

    segment_id: str
    duration_ms: int
    start_ms: int
    end_ms: int
    speaker_id: str
    speaker_name: str | None
    text: str
    sentiment: SentimentPrediction | None = None

    @property
    def duration(self) -> int:
        return self.end_ms - self.start_ms

    def with_sentiment(self, sentiment: SentimentPrediction) -> "AnnotatedSegment":
        """Create a new segment with sentiment attached."""
        return AnnotatedSegment(
            segment_id=self.segment_id,
            duration_ms=self.duration,
            start_ms=self.start_ms,
            end_ms=self.end_ms,
            speaker_id=self.speaker_id,
            speaker_name=self.speaker_name,
            text=self.text,
            sentiment=sentiment,
        )

    def to_dict(self) -> dict[str, Any]:
        result = {
            "segment_id": self.segment_id,
            "duration_ms": self.duration_ms,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "speaker_id": self.speaker_id,
            "speaker_name": self.speaker_name,
            "text": self.text,
        }
        if self.sentiment:
            result["sentiment"] = self.sentiment.to_dict()
        return result


@dataclass(frozen=True, slots=True)
class AnnotatedSegment:
    """A segment with all annotations: transcript and inferred labels."""

    segment_id: str
    duration_ms: int
    start_ms: int
    end_ms: int
    speaker_id: str
    speaker_name: str | None
    text: str
    sentiment: SentimentPrediction | None = None

    @property
    def duration(self) -> int:
        return self.end_ms - self.start_ms

    def to_dict(self) -> dict[str, Any]:
        result = {
            "segment_id": self.segment_id,
            "duration_ms": self.duration_ms,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "speaker_id": self.speaker_id,
            "speaker_name": self.speaker_name,
            "text": self.text,
        }
        if self.sentiment:
            result["sentiment"] = self.sentiment.to_dict()
        return result


# ---------------------------------------------------------------------------
# Sentiment Timeline and Metrics
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SentimentTimeline:
    """A chronological timeline of sentiment predictions."""

    predictions: list[dict[str, Any]] = field(default_factory=list)
    meeting_duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "meeting_duration_ms": self.meeting_duration_ms,
            "predictions": list(self.predictions),
        }


@dataclass
class SentimentMetrics:
    """Aggregated sentiment and engagement metrics for a transcript."""

    speaker_engagement: dict[str, SpeakerEngagement] = field(default_factory=dict)
    sentiment_timeline: SentimentTimeline = field(default_factory=SentimentTimeline)
    inference_time_s: float = 0.0
    model_version: str = ""
    total_segments: int = 0
    segments_with_sentiment: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "speaker_engagement": {
                sid: engagement.to_dict() for sid, engagement in self.speaker_engagement.items()
            },
            "sentiment_timeline": self.sentiment_timeline.to_dict(),
            "inference_time_s": round(self.inference_time_s, 4),
            "model_version": self.model_version,
            "total_segments": self.total_segments,
            "segments_with_sentiment": self.segments_with_sentiment,
        }

    def for_dict(self) -> dict[str, Any]:
        """JSON-serializable dict with to_jsonable conversion."""
        return to_jsonable(self.to_dict())


# ---------------------------------------------------------------------------
# Model Configuration
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SentimentModelConfig:
    """Configuration for sentiment analysis model."""

    model_name: str = "cardiffnlp/twitter-roberta-base-sentiment-latest"
    device: str = "auto"
    batch_size: int = 16
    max_length: int = 256
    truncation: bool = True
    label_mapping: dict[str, str] | None = None
    confidence_threshold: float = 0.5

    def __post_init__(self) -> None:
        # Normalize label mapping to use SentimentClass values
        if self.label_mapping is None:
            object.__setattr__(
                self,
                "label_mapping",
                MODEL_SENTIMENT_LABEL_MAPPING,
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_name": self.model_name,
            "device": self.device,
            "batch_size": self.batch_size,
            "max_length": self.max_length,
            "truncation": self.truncation,
            "label_mapping": self.label_mapping,
            "confidence_threshold": self.confidence_threshold,
        }


# ---------------------------------------------------------------------------
# Serialization Protocol
# ---------------------------------------------------------------------------


_SENTIMENT_SERDE_FIELDS = {
    "sentiment_prediction",
    "speaker_turn",
    "annotated_segment",
}