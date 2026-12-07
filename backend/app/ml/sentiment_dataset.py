"""Sentiment dataset loading and preparation utilities."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from app.domain.sentiment import SpeakerTurn, TranscriptSegment

_log = structlog.get_logger("app.ml.sentiment_dataset")


class SentimentDatasetError(Exception):
    """Error loading sentiment dataset."""


@dataclass(frozen=True, slots=True)
class SentimentExample:
    """A single example for sentiment training/validation."""

    text: str
    sentiment: str  # positive, neutral, negative
    speaker_id: str | None = None
    meeting_id: str | None = None


def load_transcript_segments(tsv_path: Path) -> list[TranscriptSegment]:
    """Load transcript segments from AMI TSV format.

    Expected TSV format (tab-separated):
    - row_idx: int
    - split: str (train/dev/test)
    - meeting_id: str
    - speaker_id: str
    - text: str

    Returns segments ordered by start time within each meeting.
    """
    if not tsv_path.exists():
        raise SentimentDatasetError(f"TSV file not found: {tsv_path}")

    segments: list[TranscriptSegment] = []
    speakers: dict[str, str | None] = {}

    with open(tsv_path, "r", encoding="utf-8") as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("row_idx") or line.startswith("#"):
                continue

            parts = line.split("\t")
            if len(parts) < 5:
                _log.warning("malformed_line", line_number=line_num, parts=len(parts))
                continue

            try:
                row_idx = int(parts[0])
                _split = parts[1]
                meeting_id = parts[2]
                speaker_id = parts[3]
                text = parts[4]
            except (ValueError, IndexError) as e:
                _log.warning("parse_error", line_number=line_num, error=str(e))
                continue

            # Estimate timestamps from word count (placeholder - use real alignment if available)
            # Average speaking rate: ~150 words per minute = ~500ms per word
            word_count = max(1, len(text.split()))
            estimated_duration_ms = word_count * 300  # conservative estimate

            segment = TranscriptSegment(
                segment_id=f"{meeting_id}_{row_idx}",
                duration_ms=estimated_duration_ms,
                start_ms=row_idx * 5000,  # placeholder spacing
                end_ms=row_idx * 5000 + estimated_duration_ms,
                speaker_id=speaker_id,
                speaker_name=speakers.get(speaker_id),
                text=text,
            )
            segments.append(segment)

    # Sort by meeting and start time
    segments.sort(key=lambda s: (s.start_ms, s.meeting_id if hasattr(s, 'meeting_id') else ""))

    _log.info("loaded_segments", count=len(segments), file=str(tsv_path))
    return segments


def load_sentiment_jsonl(path: Path) -> list[SentimentExample]:
    """Load sentiment examples from a JSONL file.

    Expected format per line:
    {
        "text": "string",
        "sentiment": "positive|neutral|negative",
        "speaker_id": "string (optional)",
        "meeting_id": "string (optional)"
    }
    """
    if not path.exists():
        raise SentimentDatasetError(f"File not found: {path}")

    examples: list[SentimentExample] = []
    with open(path, "r", encoding="utf-8") as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue

            try:
                data = json.loads(line)
            except json.JSONDecodeError as e:
                _log.warning("json_error", line=line_num, error=str(e))
                continue

            try:
                example = SentimentExample(
                    text=data["text"],
                    sentiment=data["sentiment"],
                    speaker_id=data.get("speaker_id"),
                    meeting_id=data.get("meeting_id"),
                )
                examples.append(example)
            except KeyError as e:
                _log.warning("missing_field", line=line_num, field=str(e))
                continue

    _log.info("loaded_examples", count=len(examples), file=str(path))
    return examples


def group_segments_by_meeting(segments: list[TranscriptSegment]) -> dict[str, list[TranscriptSegment]]:
    """Group segments by meeting ID for proper train/val/test splits."""
    if not segments:
        return {}

    groups: dict[str, list[TranscriptSegment]] = {}
    for seg in segments:
        meeting_id = seg.speaker_id[:3] if seg.speaker_id else "unknown"
        # Use a simple heuristic to derive meeting from segment
        # In real data, you'd have proper meeting_id in the segment
        if not hasattr(seg, "meeting_id") or not seg.meeting_id:
            # Derive from speaker_id or use a default
            meeting_id = f"meeting_{hash(seg.speaker_id) % 100 if seg.speaker_id else 0}"
        else:
            meeting_id = seg.meeting_id

        if meeting_id not in groups:
            groups[meeting_id] = []
        groups[meeting_id].append(seg)

    return groups


def group_turns_by_meeting(turns: list[SpeakerTurn]) -> dict[str, list[SpeakerTurn]]:
    """Group turns by meeting for proper train/val/test splits."""
    groups: dict[str, list[SpeakerTurn]] = {}
    for turn in turns:
        # Derive meeting ID from speaker or use provided meeting_id
        meeting_id = getattr(turn, "meeting_id", None) or f"meeting_{hash(turn.speaker_id) % 100 if turn.speaker_id else 0}"
        if meeting_id not in groups:
            groups[meeting_id] = []
        groups[meeting_id].append(turn)
    return groups