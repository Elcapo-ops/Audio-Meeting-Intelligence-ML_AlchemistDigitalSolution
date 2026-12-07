"""Transcript domain models.

Every value here comes from the model output: timestamps and text are passed
through untouched, and fields the model does not provide stay ``None``. The only
derived value is ``confidence`` (documented in :func:`segment_confidence`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.domain.serialization import to_jsonable

TRANSCRIPT_SCHEMA_VERSION = 1


def segment_confidence(avg_logprob: float | None) -> float | None:
    """Derive a 0..1 confidence from Whisper's mean token log-probability.

    Whisper does not emit a probability per segment. ``exp(avg_logprob)`` is the
    geometric-mean token probability, which is exactly what the model reports,
    mapped into [0, 1]. When the model reports no log-probability the value is
    ``None`` rather than an invented number.
    """
    if avg_logprob is None or not math.isfinite(avg_logprob):
        return None
    return round(max(0.0, min(1.0, math.exp(avg_logprob))), 4)


@dataclass(frozen=True, slots=True)
class TranscriptWord:
    """A word as reported by the model (only with ``word_timestamps``)."""

    start_time: float
    end_time: float
    text: str
    confidence: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "start_time": self.start_time,
            "end_time": self.end_time,
            "text": self.text,
            "confidence": self.confidence,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> TranscriptWord:
        return cls(
            start_time=float(payload["start_time"]),
            end_time=float(payload["end_time"]),
            text=str(payload["text"]),
            confidence=payload.get("confidence"),
        )


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    """Standard segment structure: start, end, text, confidence, language."""

    start_time: float
    end_time: float
    text: str
    confidence: float | None
    language: str | None
    # Additional real model metadata; None means the model did not provide it.
    avg_logprob: float | None = None
    no_speech_prob: float | None = None
    compression_ratio: float | None = None
    temperature: float | None = None
    segment_id: int | None = None
    words: tuple[TranscriptWord, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.segment_id,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "text": self.text,
            "confidence": self.confidence,
            "language": self.language,
            "avg_logprob": self.avg_logprob,
            "no_speech_prob": self.no_speech_prob,
            "compression_ratio": self.compression_ratio,
            "temperature": self.temperature,
            "words": [word.to_dict() for word in self.words],
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> TranscriptSegment:
        return cls(
            start_time=float(payload["start_time"]),
            end_time=float(payload["end_time"]),
            text=str(payload["text"]),
            confidence=payload.get("confidence"),
            language=payload.get("language"),
            avg_logprob=payload.get("avg_logprob"),
            no_speech_prob=payload.get("no_speech_prob"),
            compression_ratio=payload.get("compression_ratio"),
            temperature=payload.get("temperature"),
            segment_id=payload.get("id"),
            words=tuple(
                TranscriptWord.from_dict(word) for word in payload.get("words") or ()
            ),
        )


@dataclass(frozen=True, slots=True)
class LanguageDetection:
    """Detected language and the alternatives the model ranked."""

    language: str | None
    probability: float | None
    requested_language: str | None = None
    alternatives: tuple[tuple[str, float], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "language": self.language,
            "probability": self.probability,
            "requested_language": self.requested_language,
            "alternatives": [{"language": code, "probability": prob} for code, prob in self.alternatives],
        }


@dataclass(frozen=True, slots=True)
class ASRModelInfo:
    """Which model produced the transcript."""

    model: str
    device: str
    compute_type: str
    beam_size: int
    vad_filter: bool
    word_timestamps: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "device": self.device,
            "compute_type": self.compute_type,
            "beam_size": self.beam_size,
            "vad_filter": self.vad_filter,
            "word_timestamps": self.word_timestamps,
        }


@dataclass(frozen=True, slots=True)
class TranscriptionMetrics:
    """Measured inference cost, not estimates."""

    inference_time_s: float
    audio_duration_s: float
    audio_duration_after_vad_s: float | None
    realtime_factor: float | None
    segment_count: int
    character_count: int
    word_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        # Measured values are persisted as measured; rounding a fast inference
        # (milliseconds, or a mocked model) to 3 decimals would report 0.0.
        return {
            "inference_time_s": self.inference_time_s,
            "audio_duration_s": self.audio_duration_s,
            "audio_duration_after_vad_s": self.audio_duration_after_vad_s,
            "realtime_factor": self.realtime_factor,
            "segment_count": self.segment_count,
            "character_count": self.character_count,
            "word_count": self.word_count,
        }


@dataclass(frozen=True, slots=True)
class ProgressEvent:
    """Emitted while segments stream out of the model."""

    processed_s: float
    total_s: float | None
    ratio: float
    segment_count: int


@dataclass(frozen=True, slots=True)
class TranscriptionResult:
    audio_path: Path
    language: LanguageDetection
    segments: tuple[TranscriptSegment, ...]
    model: ASRModelInfo
    metrics: TranscriptionMetrics
    warnings: tuple[str, ...] = ()
    schema_version: int = TRANSCRIPT_SCHEMA_VERSION

    @property
    def text(self) -> str:
        return " ".join(segment.text.strip() for segment in self.segments).strip()

    def to_dict(self) -> dict[str, Any]:
        return to_jsonable(
            {
                "schema_version": self.schema_version,
                "audio_path": str(self.audio_path),
                "text": self.text,
                "language": self.language.to_dict(),
                "model": self.model.to_dict(),
                "metrics": self.metrics.to_dict(),
                "warnings": list(self.warnings),
                "segments": [segment.to_dict() for segment in self.segments],
            }
        )
