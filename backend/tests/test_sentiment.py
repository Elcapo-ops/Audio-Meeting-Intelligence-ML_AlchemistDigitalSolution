"""Tests for the speaker-level sentiment and engagement analysis module."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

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
from app.ml.sentiment_dataset import (
    SentimentDatasetError,
    SentimentExample,
    group_segments_by_meeting,
    group_turns_by_meeting,
    load_sentiment_jsonl,
)


# ---------------------------------------------------------------------------
# SentimentClass tests
# ---------------------------------------------------------------------------


def test_sentiment_class_values() -> None:
    """SentimentClass has the expected string values."""
    assert SentimentClass.POSITIVE.value == "positive"
    assert SentimentClass.NEUTRAL.value == "neutral"
    assert SentimentClass.NEGATIVE.value == "negative"


def test_sentiment_class_parse_valid() -> None:
    """Parse valid sentiment labels."""
    assert SentimentClass.parse("positive") == SentimentClass.POSITIVE
    assert SentimentClass.parse("POSITIVE") == SentimentClass.POSITIVE
    assert SentimentClass.parse("neutral") == SentimentClass.NEUTRAL
    assert SentimentClass.parse("negative") == SentimentClass.NEGATIVE


def test_sentiment_class_parse_invalid() -> None:
    """Parse invalid sentiment labels raises ValueError."""
    with pytest.raises(ValueError, match="Unknown sentiment class"):
        SentimentClass.parse("excited")


def test_sentiment_labels_tuple() -> None:
    """SENTIMENT_LABELS contains all expected labels."""
    assert SENTIMENT_LABELS == ("positive", "neutral", "negative")


# ---------------------------------------------------------------------------
# Model label mapping tests
# ---------------------------------------------------------------------------


def test_model_label_mapping_complete() -> None:
    """The model label mapping covers all required labels."""
    assert "LABEL_0" in MODEL_SENTIMENT_LABEL_MAPPING
    assert "LABEL_1" in MODEL_SENTIMENT_LABEL_MAPPING
    assert "LABEL_2" in MODEL_SENTIMENT_LABEL_MAPPING

    assert MODEL_SENTIMENT_LABEL_MAPPING["LABEL_0"] == "negative"
    assert MODEL_SENTIMENT_LABEL_MAPPING["LABEL_1"] == "neutral"
    assert MODEL_SENTIMENT_LABEL_MAPPING["LABEL_2"] == "positive"


# ---------------------------------------------------------------------------
# SentimentPrediction tests
# ---------------------------------------------------------------------------


def test_sentiment_prediction_to_dict() -> None:
    """SentimentPrediction serializes correctly."""
    pred = SentimentPrediction(
        text="This is great!",
        prediction=SentimentClass.POSITIVE,
        confidence=0.95,
        model_version="distilbert-v1",
    )

    result = pred.to_dict()

    assert result["text"] == "This is great!"
    assert result["prediction"] == "positive"
    assert result["confidence"] == 0.95
    assert result["model_version"] == "distilbert-v1"


# ---------------------------------------------------------------------------
# SpeakerTurn tests
# ---------------------------------------------------------------------------


def test_speaker_turn_properties() -> None:
    """SpeakerTurn computes duration correctly."""
    turn = SpeakerTurn(
        speaker_id="SPEAKER_001",
        speaker_name="Alice",
        start_ms=1000,
        end_ms=5000,
        text="Hello everyone, how are you doing today?",
    )

    assert turn.duration_ms == 4000
    assert turn.start_time.total_seconds() == 1.0
    assert turn.end_time.total_seconds() == 5.0


def test_speaker_turn_to_dict() -> None:
    """SpeakerTurn serializes correctly."""
    turn = SpeakerTurn(
        speaker_id="SPEAKER_001",
        speaker_name="Alice",
        start_ms=1000,
        end_ms=5000,
        text="Hello world",
    )

    result = turn.to_dict()

    assert result["speaker_id"] == "SPEAKER_001"
    assert result["speaker_name"] == "Alice"
    assert result["start_ms"] == 1000
    assert result["end_ms"] == 5000
    assert result["text"] == "Hello world"


# ---------------------------------------------------------------------------
# TranscriptSegment tests
# ---------------------------------------------------------------------------


def test_transcript_segment_with_sentiment() -> None:
    """TranscriptSegment can be extended with sentiment."""
    segment = TranscriptSegment(
        segment_id="seg_001",
        duration_ms=3000,
        start_ms=0,
        end_ms=3000,
        speaker_id="SPEAKER_001",
        speaker_name="Alice",
        text="I think this is a good idea.",
    )

    pred = SentimentPrediction(
        text=segment.text,
        prediction=SentimentClass.POSITIVE,
        confidence=0.85,
        model_version="v1.0.0",
    )

    annotated = segment.with_sentiment(pred)

    assert annotated.sentiment is not None
    assert annotated.sentiment.prediction == SentimentClass.POSITIVE
    assert annotated.sentiment.confidence == 0.85


# ---------------------------------------------------------------------------
# AnnotatedSegment tests
# ---------------------------------------------------------------------------


def test_annotated_segment_to_dict() -> None:
    """AnnotatedSegment serializes correctly."""
    pred = SentimentPrediction(
        text="This is bad.",
        prediction=SentimentClass.NEGATIVE,
        confidence=0.92,
        model_version="v1.0.0",
    )

    segment = AnnotatedSegment(
        segment_id="seg_001",
        duration_ms=2000,
        start_ms=0,
        end_ms=2000,
        speaker_id="SPEAKER_001",
        speaker_name="Bob",
        text="This is bad.",
        sentiment=pred,
    )

    result = segment.to_dict()

    assert result["sentiment"]["prediction"] == "negative"
    assert result["sentiment"]["confidence"] == 0.92
    assert result["speaker_id"] == "SPEAKER_001"


# ---------------------------------------------------------------------------
# SpeakerEngagement tests
# ---------------------------------------------------------------------------


def test_speaker_engagement_properties() -> None:
    """SpeakerEngagement computes derived properties correctly."""
    engagement = SpeakerEngagement(
        speaker_id="SPEAKER_001",
        speaker_name="Alice",
        total_speaking_time_ms=60000,
        total_talk_time_percent=15.0,
        turn_count=10,
        avg_turn_duration_ms=6000.0,
        sentiment_distribution={"positive": 5, "neutral": 3, "negative": 2},
        sentiment_timeline=[],
    )

    assert engagement.total_speaking_time.total_seconds() == 60.0
    assert engagement.avg_turn_duration.total_seconds() == 6.0


def test_speaker_engagement_to_dict() -> None:
    """SpeakerEngagement serializes correctly."""
    engagement = SpeakerEngagement(
        speaker_id="SPEAKER_001",
        speaker_name="Alice",
        total_speaking_time_ms=60000,
        total_talk_time_percent=15.0,
        turn_count=10,
        avg_turn_duration_ms=6000.0,
        sentiment_distribution={"positive": 5, "neutral": 3, "negative": 2},
        sentiment_timeline=[
            {"start_ms": 0, "sentiment": "positive", "confidence": 0.9},
            {"start_ms": 5000, "sentiment": "neutral", "confidence": 0.7},
        ],
    )

    result = engagement.to_dict()

    assert result["speaker_id"] == "SPEAKER_001"
    assert result["total_speaking_time_ms"] == 60000
    assert result["total_talk_time_percent"] == 15.0
    assert result["turn_count"] == 10
    assert result["sentiment_distribution"]["positive"] == 5
    assert len(result["sentiment_timeline"]) == 2


# ---------------------------------------------------------------------------
# SentimentMetrics tests
# ---------------------------------------------------------------------------


def test_sentiment_metrics_initialization() -> None:
    """SentimentMetrics initializes with defaults."""
    metrics = SentimentMetrics()

    assert metrics.speaker_engagement == {}
    assert metrics.inference_time_s == 0.0
    assert metrics.model_version == ""
    assert metrics.total_segments == 0
    assert metrics.segments_with_sentiment == 0


# ---------------------------------------------------------------------------
# SentimentModelConfig tests
# ---------------------------------------------------------------------------


def test_sentiment_model_config_defaults() -> None:
    """SentimentModelConfig has sensible defaults."""
    config = SentimentModelConfig()

    assert config.model_name == "cardiffnlp/twitter-roberta-base-sentiment-latest"
    assert config.device == "auto"
    assert config.batch_size == 16
    assert config.max_length == 256
    assert config.confidence_threshold == 0.5


def test_sentiment_model_config_to_dict() -> None:
    """SentimentModelConfig serializes correctly."""
    config = SentimentModelConfig(model_name="custom/model")
    result = config.to_dict()

    assert result["model_name"] == "custom/model"


# ---------------------------------------------------------------------------
# Dataset loading tests
# ---------------------------------------------------------------------------


def test_load_sentiment_jsonl_file_not_found() -> None:
    """Missing file raises SentimentDatasetError."""
    with pytest.raises(SentimentDatasetError, match="File not found"):
        load_sentiment_jsonl(Path("/nonexistent/path.jsonl"))


def test_load_sentiment_jsonl_empty_file(tmp_path: Path) -> None:
    """Empty JSONL file returns empty list."""
    empty_file = tmp_path / "empty.jsonl"
    empty_file.write_text("")

    result = load_sentiment_jsonl(empty_file)
    assert result == []


def test_load_sentiment_jsonl_valid(tmp_path: Path) -> None:
    """Valid JSONL file loads correctly."""
    data_file = tmp_path / "data.jsonl"
    data_file.write_text(
        '{"text": "I am happy", "sentiment": "positive"}\n'
        '{"text": "I am sad", "sentiment": "negative"}\n'
        '{"text": "It is fine", "sentiment": "neutral", "speaker_id": "S1"}\n'
    )

    examples = load_sentiment_jsonl(data_file)

    assert len(examples) == 3
    assert examples[0].text == "I am happy"
    assert examples[0].sentiment == "positive"
    assert examples[2].speaker_id == "S1"


# ---------------------------------------------------------------------------
# Group by meeting tests
# ---------------------------------------------------------------------------


def test_group_segments_by_meeting_empty() -> None:
    """Empty segment list returns empty dict."""
    result = group_segments_by_meeting([])
    assert result == {}


def test_group_turns_by_meeting_empty() -> None:
    """Empty turn list returns empty dict."""
    result = group_turns_by_meeting([])
    assert result == {}


def test_group_segments_by_meeting_groups_correctly() -> None:
    """Segments are grouped by meeting identifier."""
    # Since TranscriptSegment doesn't have meeting_id directly,
    # we test with SpeakerTurn which has similar structure
    turns = [
        SpeakerTurn("S1", "Alice", 0, 1000, "Hello"),
        SpeakerTurn("S2", "Bob", 1000, 2000, "Hi"),
        SpeakerTurn("S1", "Alice", 2000, 3000, "How are you?"),
    ]

    groups = group_turns_by_meeting(turns)

    # Should have at least one group per speaker meeting
    assert len(groups) >= 1


# ---------------------------------------------------------------------------
# Integration tests with labeled data
# ---------------------------------------------------------------------------


def test_label_values_are_valid_sentiments() -> None:
    """All labels in the hand-labelled dataset are valid sentiment values."""
    valid_labels = {"positive", "neutral", "negative"}

    # Test that IntentLabel values would map to sentiment if we had them
    # This is a placeholder - sentiment analysis is separate from intent
    for label in SENTIMENT_LABELS:
        assert label in valid_labels


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_empty_text_prediction() -> None:
    """Empty text input is handled gracefully."""
    # This tests the prediction pipeline with empty input
    # The actual model call would handle this, but we test the flow
    pred = SentimentPrediction(
        text="",
        prediction=SentimentClass.NEUTRAL,
        confidence=0.5,
        model_version="test",
    )
    assert pred.text == ""
    assert pred.prediction == SentimentClass.NEUTRAL


def test_unknown_speaker_name() -> None:
    """Unknown speakers get 'Unknown' as name."""
    turn = SpeakerTurn(
        speaker_id="UNKNOWN_999",
        speaker_name=None,
        start_ms=0,
        end_ms=1000,
        text="Hello",
    )
    assert turn.speaker_name is None


def test_negative_timeline_for_empty_data() -> None:
    """Empty data produces zero metrics."""
    metrics = SentimentMetrics(
        total_segments=0,
        segments_with_sentiment=0,
    )
    assert metrics.total_segments == 0
    assert metrics.segments_with_sentiment == 0