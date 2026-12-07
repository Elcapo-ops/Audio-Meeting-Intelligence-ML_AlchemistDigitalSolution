"""Speaker-level sentiment and engagement analysis service.

This service provides sentiment analysis using a HuggingFace transformer model,
with aggregation by speaker and timeline generation.

Model: cardiffnlp/twitter-roberta-base-sentiment-latest
Documentation: https://huggingface.co/cardiffnlp/twitter-roberta-base-sentiment-latest

The model maps:
  LABEL_0 -> negative
  LABEL_1 -> neutral  
  LABEL_2 -> positive
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import structlog

from app.domain.sentiment import (
    MODEL_SENTIMENT_LABEL_MAPPING,
    AnnotatedSegment,
    SENTIMENT_LABELS,
    SentimentClass,
    SentimentMetrics,
    SentimentModelConfig,
    SentimentPrediction,
    SpeakerEngagement,
    SpeakerTurn,
    TranscriptSegment,
)

if TYPE_CHECKING:
    from transformers import PreTrainedModel, PreTrainedTokenizer


_log = structlog.get_logger("app.services.sentiment")


class SentimentServiceError(Exception):
    """Base exception for sentiment service errors."""


class SentimentTransformerUnavailableError(SentimentServiceError):
    """Transformer stack is not installed."""


class SentimentModelLoadError(SentimentServiceError):
    """Failed to load the sentiment model."""


def is_transformer_available() -> bool:
    """Check if transformers and torch are available."""
    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401
    except Exception:
        return False
    return True


def _require_transformer_stack() -> tuple:
    """Import or raise with guidance."""
    try:
        import torch
        import transformers
    except Exception as exc:
        raise SentimentTransformerUnavailableError(
            "The sentiment analysis backend needs 'transformers' and 'torch'. "
            "Install them with: pip install transformers torch"
        ) from exc
    return torch, transformers


@dataclass
class SentimentAnalyzer:
    """Transformer-based sentiment analyzer."""

    model: PreTrainedModel
    tokenizer: PreTrainedTokenizer
    device: str
    model_version: str

    def predict(self, texts: list[str]) -> list[SentimentPrediction]:
        """Predict sentiment for a batch of texts."""
        if not texts:
            return []

        import torch

        encoded = self.tokenizer(
            texts,
            padding=True,
            truncation=True,
            max_length=256,
            return_tensors="pt",
        )
        encoded = {k: v.to(self.device) for k, v in encoded.items()}

        self.model.eval()
        with torch.no_grad():
            logits = self.model(**encoded).logits
            probs = torch.nn.functional.softmax(logits, dim=-1)

        predictions: list[SentimentPrediction] = []
        for text, prob_row in zip(texts, probs):
            prob_values = prob_row.cpu().tolist()
            # Map label indices to sentiment classes
            label_idx = int(max(range(len(prob_values)), key=lambda i: prob_values[i]))
            sentiment_label = _idx_to_sentiment(label_idx)
            confidence = prob_values[label_idx]

            predictions.append(
                SentimentPrediction(
                    text=text,
                    prediction=sentiment_label,
                    confidence=confidence,
                    model_version=self.model_version,
                )
            )

        return predictions


def _idx_to_sentiment(idx: int) -> SentimentClass:
    """Convert model output index to SentimentClass."""
    # cardiffnlp/twitter-roberta-base-sentiment-latest outputs 3 classes
    # 0 = negative, 1 = neutral, 2 = positive
    mapping = {
        0: SentimentClass.NEGATIVE,
        1: SentimentClass.NEUTRAL,
        2: SentimentClass.POSITIVE,
    }
    return mapping.get(idx, SentimentClass.NEUTRAL)


def load_sentiment_model(config: SentimentModelConfig) -> SentimentAnalyzer:
    """Load the sentiment model from HuggingFace or local cache."""
    torch, transformers = _require_transformer_stack()

    # Determine device
    device = config.device
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"

    _log.info("loading_sentiment_model", model=config.model_name, device=device)

    tokenizer = transformers.AutoTokenizer.from_pretrained(config.model_name)
    model = transformers.AutoModelForSequenceClassification.from_pretrained(
        config.model_name
    )
    model = model.to(device)

    # Extract model version from config or use model name
    model_version = config.model_name.split("/")[-1]

    return SentimentAnalyzer(
        model=model,
        tokenizer=tokenizer,
        device=device,
        model_version=model_version,
    )


def analyze_segments(
    segments: list[TranscriptSegment],
    config: SentimentModelConfig | None = None,
) -> SentimentMetrics:
    """Analyze sentiment for a list of transcript segments."""
    if not is_transformer_available():
        raise SentimentTransformerUnavailableError(
            "Sentiment analysis requires transformers and torch. "
            "Install with: pip install transformers torch"
        )

    config = config or SentimentModelConfig()

    start_time = time.perf_counter()
    analyzer = load_sentiment_model(config)

    # Predict sentiment for all segments
    texts = [seg.text for seg in segments]
    predictions = analyzer.predict(texts)

    # Attach predictions to segments
    annotated = [
        seg.with_sentiment(pred) for seg, pred in zip(segments, predictions)
    ]

    inference_time = time.perf_counter() - start_time

    # Aggregate by speaker
    speaker_engagement = _aggregate_by_speaker(segments, predictions)

    # Build sentiment timeline
    timeline = _build_sentiment_timeline(annotated, segments)

    return SentimentMetrics(
        speaker_engagement=speaker_engagement,
        sentiment_timeline=timeline,
        inference_time_s=inference_time,
        model_version=analyzer.model_version,
        total_segments=len(segments),
        segments_with_sentiment=len(annotated),
    )


def analyze_turns(
    turns: list[SpeakerTurn],
    config: SentimentModelConfig | None = None,
) -> SentimentMetrics:
    """Analyze sentiment for a list of speaker turns."""
    if not is_transformer_available():
        raise SentimentTransformerUnavailableError(
            "Sentiment analysis requires transformers and torch."
        )

    config = config or SentimentModelConfig()

    start_time = time.perf_counter()
    analyzer = load_sentiment_model(config)

    # Predict sentiment for all turns
    texts = [turn.text for turn in turns]
    predictions = analyzer.predict(texts)

    # Attach predictions
    annotated: list[AnnotatedSegment] = []
    for turn, pred in zip(turns, predictions):
        annotated.append(
            AnnotatedSegment(
                segment_id=f"turn_{turns.index(turn)}",
                duration_ms=turn.duration_ms,
                start_ms=turn.start_ms,
                end_ms=turn.end_ms,
                speaker_id=turn.speaker_id,
                speaker_name=turn.speaker_name,
                text=turn.text,
                sentiment=pred,
            )
        )

    inference_time = time.perf_counter() - start_time

    # Aggregate by speaker
    speaker_engagement = _aggregate_by_speaker_turns(turns, predictions)

    # Build timeline
    timeline = _build_timeline_from_turns(annotated)

    return SentimentMetrics(
        speaker_engagement=speaker_engagement,
        sentiment_timeline=timeline,
        inference_time_s=inference_time,
        model_version=analyzer.model_version,
        total_segments=len(turns),
        segments_with_sentiment=len(annotated),
    )


def _aggregate_by_speaker(
    segments: list[TranscriptSegment],
    predictions: list[SentimentPrediction],
) -> dict[str, SpeakerEngagement]:
    """Aggregate predictions by speaker for transcript segments."""
    from app.domain.sentiment import SentimentTimeline

    speaker_data: dict[str, dict] = {}

    for seg, pred in zip(segments, predictions):
        sid = seg.speaker_id
        if sid not in speaker_data:
            speaker_data[sid] = {
                "speaker_name": seg.speaker_name or "Unknown",
                "total_time_ms": 0,
                "turn_count": 0,
                "sentiment_counts": {"positive": 0, "neutral": 0, "negative": 0},
                "timeline": [],
            }

        speaker_data[sid]["total_time_ms"] += seg.duration_ms
        speaker_data[sid]["turn_count"] += 1

        # Sentiment count
        sentiment_key = pred.prediction.value
        speaker_data[sid]["sentiment_counts"][sentiment_key] += 1

        # Timeline entry
        speaker_data[sid]["timeline"].append({
            "start_ms": seg.start_ms,
            "end_ms": seg.end_ms,
            "sentiment": pred.prediction.value,
            "confidence": pred.confidence,
            "text": pred.text,
        })

    # Calculate meeting total for percentages
    total_meeting_time = sum(d["total_time_ms"] for d in speaker_data.values())

    result = {}
    for sid, data in speaker_data.items():
        # Calculate average turn duration
        avg_turn = data["total_time_ms"] / data["turn_count"] if data["turn_count"] > 0 else 0

        # Calculate talk time percentage
        talk_pct = (data["total_time_ms"] / total_meeting_time * 100) if total_meeting_time > 0 else 0

        result[sid] = SpeakerEngagement(
            speaker_id=sid,
            speaker_name=data["speaker_name"],
            total_speaking_time_ms=data["total_time_ms"],
            total_talk_time_percent=talk_pct,
            turn_count=data["turn_count"],
            avg_turn_duration_ms=avg_turn,
            sentiment_distribution=data["sentiment_counts"],
            sentiment_timeline=data["timeline"],
        )

    return result


def _aggregate_by_speaker_turns(
    turns: list[SpeakerTurn],
    predictions: list[SentimentPrediction],
) -> dict[str, SpeakerEngagement]:
    """Aggregate predictions by speaker for speaker turns."""
    speaker_data: dict[str, dict] = {}

    for turn, pred in zip(turns, predictions):
        sid = turn.speaker_id
        if sid not in speaker_data:
            speaker_data[sid] = {
                "speaker_name": turn.speaker_name or "Unknown",
                "total_time_ms": 0,
                "turn_count": 0,
                "sentiment_counts": {"positive": 0, "neutral": 0, "negative": 0},
                "timeline": [],
            }

        duration = turn.duration_ms
        speaker_data[sid]["total_time_ms"] += duration
        speaker_data[sid]["turn_count"] += 1

        sentiment_key = pred.prediction.value
        speaker_data[sid]["sentiment_counts"][sentiment_key] += 1

        speaker_data[sid]["timeline"].append({
            "timestamp": turn.start_ms,
            "sentiment": pred.prediction.value,
            "confidence": pred.confidence,
        })

    total_meeting_time = sum(d["total_time_ms"] for d in speaker_data.values())

    result = {}
    for sid, data in speaker_data.items():
        avg_turn = data["total_time_ms"] / data["turn_count"] if data["turn_count"] > 0 else 0
        talk_pct = (data["total_time_ms"] / total_meeting_time * 100) if total_meeting_time > 0 else 0

        result[sid] = SpeakerEngagement(
            speaker_id=sid,
            speaker_name=data["speaker_name"],
            total_speaking_time_ms=data["total_time_ms"],
            total_talk_time_percent=talk_pct,
            turn_count=data["turn_count"],
            avg_turn_duration_ms=avg_turn,
            sentiment_distribution=data["sentiment_counts"],
            sentiment_timeline=data["timeline"],
        )

    return result


def _build_sentiment_timeline(
    annotated: list[AnnotatedSegment],
    segments: list[TranscriptSegment],
) -> "SentimentTimeline":
    """Build chronological sentiment timeline."""
    from app.domain.sentiment import SentimentTimeline

    # Sort by start time
    sorted_items = sorted(zip(segments, annotated), key=lambda pair: pair[0].start_ms)

    predictions = []
    for (_, ann) in sorted_items:
        if ann.sentiment:
            predictions.append({
                "start_ms": ann.start_ms,
                "end_ms": ann.end_ms,
                "speaker_id": ann.speaker_id,
                "sentiment": ann.sentiment.prediction.value,
                "confidence": ann.sentiment.confidence,
            })

    # Meeting duration
    meeting_duration = max((seg.end_ms for seg in segments), default=0)

    return SentimentTimeline(
        predictions=predictions,
        meeting_duration_ms=meeting_duration,
    )


def _build_timeline_from_turns(annotated: list[AnnotatedSegment]) -> "SentimentTimeline":
    """Build timeline from annotated speaker turns."""
    from app.domain.sentiment import SentimentTimeline

    sorted_annotated = sorted(annotated, key=lambda a: a.start_ms)

    predictions = []
    for ann in sorted_annotated:
        if ann.sentiment:
            predictions.append({
                "start_ms": ann.start_ms,
                "end_ms": ann.end_ms,
                "speaker_id": ann.speaker_id,
                "sentiment": ann.sentiment.prediction.value,
                "confidence": ann.sentiment.confidence,
            })

    meeting_duration = max((a.end_ms for a in annotated), default=0)

    return SentimentTimeline(
        predictions=predictions,
        meeting_duration_ms=meeting_duration,
    )


# ---------------------------------------------------------------------------
# Model Persistence
# ---------------------------------------------------------------------------


def save_sentiment_artifacts(
    analyzer: SentimentAnalyzer,
    metadata: dict,
    output_dir: Path,
) -> dict[str, Path]:
    """Save model artifacts to disk (for future use)."""
    import json

    output_dir.mkdir(parents=True, exist_ok=True)

    # Save model config
    config_path = output_dir / "config.json"
    config_path.write_text(json.dumps(metadata, indent=2))

    return {
        "config": config_path,
    }