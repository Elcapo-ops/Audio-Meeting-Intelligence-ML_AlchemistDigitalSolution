"""Transcript-to-speaker alignment.

For every ASR segment (and word, when word timestamps exist) this computes how
much of its time each diarization speaker covers, then attributes the speaker
only when the evidence is sufficient and unambiguous. Text and timestamps are
never modified; overlapping speech is reported rather than flattened.
"""

from __future__ import annotations

import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import structlog

from app.domain.alignment import (
    ATTRIBUTION_NONE,
    ATTRIBUTION_SEGMENT,
    ATTRIBUTION_WORD,
    REASON_AMBIGUOUS,
    REASON_INSUFFICIENT_OVERLAP,
    REASON_UNKNOWN_SPEAKER,
    AlignedSegment,
    AlignedTranscript,
    AlignedWord,
    AlignmentMetrics,
    AlignmentOptions,
    OverlapInfo,
    SpeakerSummary,
)
from app.domain.speakers import SpeakerInterval, is_unknown_speaker
from app.domain.transcript import TranscriptSegment, TranscriptionResult
from app.repositories.alignments import AlignmentRepository

_log = structlog.get_logger("app.services.alignment")

# Key used for intervals whose speaker is unknown. Empty string is never a valid
# normalized speaker id, so it cannot collide with "speaker_N".
UNKNOWN_KEY = ""
_EPSILON = 1e-9


# --------------------------------------------------------------------------
# Timeline math
# --------------------------------------------------------------------------


def interval_overlap_s(
    first_start: float, first_end: float, second_start: float, second_end: float
) -> float:
    """Seconds shared by two intervals; 0 for touching or disjoint intervals."""
    return max(0.0, min(first_end, second_end) - max(first_start, second_start))


def merge_ranges(ranges: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
    """Union of possibly overlapping ranges, sorted and merged."""
    ordered = sorted((start, end) for start, end in ranges if end > start)
    if not ordered:
        return []
    merged: list[list[float]] = [[ordered[0][0], ordered[0][1]]]
    for start, end in ordered[1:]:
        if start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(start, end) for start, end in merged]


def covered_seconds(ranges: Iterable[tuple[float, float]]) -> float:
    return sum(end - start for start, end in merge_ranges(ranges))


def simultaneous_seconds(ranges: Iterable[tuple[float, float]]) -> float:
    """Wall-clock time where at least two ranges (from different speakers) overlap.

    Input ranges must be per-speaker unions (see ``merge_ranges``) so overlapping
    turns of the same speaker are not counted twice.
    """
    events: list[tuple[float, int]] = []
    for start, end in ranges:
        events.append((start, 1))
        events.append((end, -1))
    events.sort()

    total = 0.0
    active = 0
    previous: float | None = None
    for timestamp, delta in events:
        if previous is not None and active >= 2:
            total += timestamp - previous
        active += delta
        previous = timestamp
    return total


# --------------------------------------------------------------------------
# Speaker identity
# --------------------------------------------------------------------------


class SpeakerRegistry:
    """Stable, meeting-local speaker ids in order of first appearance.

    Diarization labels (``SPEAKER_00``) are local to a recording, so they are
    mapped to ``speaker_1``, ``speaker_2``, ... deterministically: sorted by the
    speaker's first turn. Unknown labels never receive an id.
    """

    def __init__(self) -> None:
        self._ids: dict[str, str] = {}

    @classmethod
    def from_intervals(cls, intervals: Iterable[SpeakerInterval]) -> SpeakerRegistry:
        registry = cls()
        for interval in sorted(intervals, key=lambda item: (item.start_time, item.end_time)):
            if not is_unknown_speaker(interval.speaker):
                registry.id_for(interval.speaker)
        return registry

    def id_for(self, raw_label: str | None) -> str | None:
        if is_unknown_speaker(raw_label):
            return None
        key = str(raw_label).strip()
        if key not in self._ids:
            self._ids[key] = f"speaker_{len(self._ids) + 1}"
        return self._ids[key]

    @property
    def ordered_ids(self) -> tuple[str, ...]:
        return tuple(self._ids.values())

    @property
    def mapping(self) -> dict[str, str]:
        return dict(self._ids)

    @staticmethod
    def label_for(speaker_id: str | None) -> str | None:
        if not speaker_id:
            return None
        suffix = speaker_id.rsplit("_", 1)[-1]
        return f"Speaker {suffix}" if suffix.isdigit() else speaker_id


# --------------------------------------------------------------------------
# Evidence and decisions
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Evidence:
    """Time each speaker covers inside a span, plus total speech coverage."""

    duration_s: float
    speaker_seconds: dict[str, float]
    coverage_s: float

    def share(self, key: str) -> float:
        if self.duration_s <= _EPSILON:
            return 0.0
        return min(1.0, self.speaker_seconds.get(key, 0.0) / self.duration_s)


@dataclass(frozen=True, slots=True)
class _Decision:
    speaker_id: str | None
    confidence: float | None
    unassigned_reason: str | None

    @property
    def assigned(self) -> bool:
        return self.speaker_id is not None


def _collect_evidence(
    start: float,
    end: float,
    intervals: Sequence[SpeakerInterval],
    registry: SpeakerRegistry,
) -> _Evidence:
    clipped: dict[str, list[tuple[float, float]]] = {}
    for interval in intervals:
        overlap_start = max(start, interval.start_time)
        overlap_end = min(end, interval.end_time)
        if overlap_end <= overlap_start:
            continue
        speaker_id = registry.id_for(interval.speaker)
        key = speaker_id if speaker_id is not None else UNKNOWN_KEY
        clipped.setdefault(key, []).append((overlap_start, overlap_end))

    speaker_seconds = {
        key: covered_seconds(ranges) for key, ranges in clipped.items()
    }
    all_ranges = [item for ranges in clipped.values() for item in ranges]
    return _Evidence(
        duration_s=max(0.0, end - start),
        speaker_seconds=speaker_seconds,
        coverage_s=covered_seconds(all_ranges),
    )


def _decide(
    evidence: _Evidence,
    *,
    min_coverage: float,
    ambiguity_margin: float,
) -> _Decision:
    if evidence.duration_s <= _EPSILON or not evidence.speaker_seconds:
        return _Decision(None, None, REASON_INSUFFICIENT_OVERLAP)

    if evidence.coverage_s / evidence.duration_s < min_coverage:
        return _Decision(None, None, REASON_INSUFFICIENT_OVERLAP)

    ranked = sorted(
        evidence.speaker_seconds.items(), key=lambda item: item[1], reverse=True
    )
    top_key, top_seconds = ranked[0]
    second_seconds = ranked[1][1] if len(ranked) > 1 else 0.0

    if second_seconds > 0 and (top_seconds - second_seconds) / evidence.duration_s < (
        ambiguity_margin
    ):
        return _Decision(None, None, REASON_AMBIGUOUS)

    if top_key == UNKNOWN_KEY:
        return _Decision(None, None, REASON_UNKNOWN_SPEAKER)

    return _Decision(top_key, round(min(1.0, top_seconds / evidence.duration_s), 4), None)


# --------------------------------------------------------------------------
# Service
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AlignmentOutcome:
    """Aligned transcript plus where it was persisted."""

    recording_id: str
    alignment_path: Path
    transcript: AlignedTranscript

    def to_dict(self) -> dict[str, Any]:
        return {
            "recording_id": self.recording_id,
            "alignment_path": str(self.alignment_path),
            "aligned_transcript": self.transcript.to_dict(),
        }


class AlignmentService:
    """Assigns diarization speakers to ASR segments and words."""

    def __init__(self, *, repository: AlignmentRepository | None = None) -> None:
        self._repository = repository

    def align(
        self,
        segments: Sequence[TranscriptSegment],
        intervals: Iterable[SpeakerInterval],
        *,
        options: AlignmentOptions | None = None,
    ) -> AlignedTranscript:
        options = options or AlignmentOptions()
        interval_list = tuple(intervals)
        registry = SpeakerRegistry.from_intervals(interval_list)

        started = time.perf_counter()
        aligned: list[AlignedSegment] = []
        # Stable denominator so input order never changes speaker numbering.
        for index, segment in enumerate(
            sorted(segments, key=lambda item: (item.start_time, item.end_time))
        ):
            aligned.append(
                self._align_segment(segment, index, interval_list, registry, options)
            )
        elapsed = time.perf_counter() - started

        speakers = self._summarize(aligned, registry)
        metrics = AlignmentMetrics(
            alignment_time_s=elapsed,
            segment_count=len(segments),
            aligned_segment_count=sum(1 for item in aligned if item.speaker_id),
            unassigned_segment_count=sum(
                1
                for item in aligned
                if item.speaker_id is None
                and item.unassigned_reason == REASON_INSUFFICIENT_OVERLAP
            ),
            ambiguous_segment_count=sum(
                1
                for item in aligned
                if item.unassigned_reason == REASON_AMBIGUOUS
            ),
            unknown_segment_count=sum(
                1
                for item in aligned
                if item.unassigned_reason == REASON_UNKNOWN_SPEAKER
            ),
            word_count=sum(len(item.words) for item in aligned),
            speaker_count=len(speakers),
            interval_count=len(interval_list),
        )
        _log.info(
            "alignment.completed",
            segments=len(aligned),
            speakers=len(speakers),
            unassigned=metrics.unassigned_segment_count,
            unknown=metrics.unknown_segment_count,
            alignment_time_s=round(elapsed, 4),
        )
        return AlignedTranscript(
            segments=tuple(aligned),
            speakers=speakers,
            metrics=metrics,
            options=options,
        )

    def align_transcription(
        self,
        transcription: TranscriptionResult,
        intervals: Iterable[SpeakerInterval],
        *,
        options: AlignmentOptions | None = None,
    ) -> AlignedTranscript:
        return self.align(transcription.segments, intervals, options=options)

    def align_recording(
        self,
        recording_id: str,
        segments: Sequence[TranscriptSegment],
        intervals: Iterable[SpeakerInterval],
        *,
        options: AlignmentOptions | None = None,
    ) -> AlignmentOutcome:
        """Align and persist ``aligned_transcript.json`` for a recording."""
        if self._repository is None:
            raise RuntimeError(
                "AlignmentService needs a repository to persist; "
                "pass repository=LocalAlignmentRepository(...)"
            )

        transcript = replace(
            self.align(segments, intervals, options=options),
            recording_id=recording_id,
        )
        path = self._repository.save(recording_id, transcript.to_dict())
        return AlignmentOutcome(
            recording_id=recording_id,
            alignment_path=path,
            transcript=transcript,
        )

    # -- internals ---------------------------------------------------------

    def _align_segment(
        self,
        segment: TranscriptSegment,
        index: int,
        intervals: Sequence[SpeakerInterval],
        registry: SpeakerRegistry,
        options: AlignmentOptions,
    ) -> AlignedSegment:
        words: tuple[AlignedWord, ...] = ()
        decision: _Decision
        attribution = ATTRIBUTION_SEGMENT

        if options.use_words and segment.words:
            words = tuple(
                self._align_word(word, intervals, registry, options)
                for word in segment.words
            )
            decision = self._decide_from_words(words, options)
            if decision.assigned:
                attribution = ATTRIBUTION_WORD
            else:
                # Words may all fall between diarization turns; the segment span
                # can still cover speech (e.g. words trimmed by VAD).
                decision = self._decide_span(
                    segment.start_time,
                    segment.end_time,
                    intervals,
                    registry,
                    options.min_coverage,
                    options.ambiguity_margin,
                )
        else:
            decision = self._decide_span(
                segment.start_time,
                segment.end_time,
                intervals,
                registry,
                options.min_coverage,
                options.ambiguity_margin,
            )

        return AlignedSegment(
            start_time=segment.start_time,
            end_time=segment.end_time,
            text=segment.text,
            speaker_id=decision.speaker_id,
            speaker_label=SpeakerRegistry.label_for(decision.speaker_id),
            confidence=decision.confidence,
            attribution=attribution if decision.assigned else ATTRIBUTION_NONE,
            unassigned_reason=decision.unassigned_reason,
            asr_confidence=segment.confidence,
            overlap=self._overlap_info(segment.start_time, segment.end_time, intervals, registry),
            segment_id=segment.segment_id if segment.segment_id is not None else index,
            words=words,
        )

    def _align_word(
        self,
        word: Any,
        intervals: Sequence[SpeakerInterval],
        registry: SpeakerRegistry,
        options: AlignmentOptions,
    ) -> AlignedWord:
        decision = self._decide_span(
            word.start_time,
            word.end_time,
            intervals,
            registry,
            options.word_min_coverage,
            options.ambiguity_margin,
        )
        return AlignedWord(
            start_time=word.start_time,
            end_time=word.end_time,
            text=word.text,
            speaker_id=decision.speaker_id,
            speaker_label=SpeakerRegistry.label_for(decision.speaker_id),
            confidence=decision.confidence,
            attribution=ATTRIBUTION_WORD if decision.assigned else ATTRIBUTION_NONE,
            unassigned_reason=decision.unassigned_reason,
        )

    def _decide_span(
        self,
        start: float,
        end: float,
        intervals: Sequence[SpeakerInterval],
        registry: SpeakerRegistry,
        min_coverage: float,
        ambiguity_margin: float,
    ) -> _Decision:
        evidence = _collect_evidence(start, end, intervals, registry)
        return _decide(
            evidence, min_coverage=min_coverage, ambiguity_margin=ambiguity_margin
        )

    def _decide_from_words(
        self, words: tuple[AlignedWord, ...], options: AlignmentOptions
    ) -> _Decision:
        """Majority by word duration among words that were actually attributed."""
        totals: dict[str, float] = {}
        for word in words:
            if word.speaker_id:
                totals[word.speaker_id] = totals.get(word.speaker_id, 0.0) + (
                    word.end_time - word.start_time
                )

        if not totals:
            return _Decision(None, None, REASON_INSUFFICIENT_OVERLAP)

        ranked = sorted(totals.items(), key=lambda item: item[1], reverse=True)
        top_id, top_seconds = ranked[0]
        second_seconds = ranked[1][1] if len(ranked) > 1 else 0.0
        total = sum(totals.values())

        if second_seconds > 0 and (top_seconds - second_seconds) / total < (
            options.ambiguity_margin
        ):
            return _Decision(None, None, REASON_AMBIGUOUS)

        return _Decision(top_id, round(min(1.0, top_seconds / total), 4), None)

    def _overlap_info(
        self,
        start: float,
        end: float,
        intervals: Sequence[SpeakerInterval],
        registry: SpeakerRegistry,
    ) -> OverlapInfo:
        clipped: dict[str, list[tuple[float, float]]] = {}
        for interval in intervals:
            overlap_start = max(start, interval.start_time)
            overlap_end = min(end, interval.end_time)
            if overlap_end <= overlap_start:
                continue
            speaker_id = registry.id_for(interval.speaker)
            key = speaker_id if speaker_id is not None else UNKNOWN_KEY
            clipped.setdefault(key, []).append((overlap_start, overlap_end))

        merged = {key: merge_ranges(ranges) for key, ranges in clipped.items()}
        ordered_ids = tuple(
            speaker_id
            for speaker_id in registry.ordered_ids
            if speaker_id in merged
        )
        overlap_s = simultaneous_seconds(
            [item for ranges in merged.values() for item in ranges]
        )
        return OverlapInfo(
            has_overlap=overlap_s > _EPSILON,
            speaker_ids=ordered_ids,
            overlap_time_s=overlap_s,
        )

    @staticmethod
    def _summarize(
        segments: Sequence[AlignedSegment], registry: SpeakerRegistry
    ) -> tuple[SpeakerSummary, ...]:
        durations: dict[str, float] = {}
        counts: dict[str, int] = {}
        words: dict[str, int] = {}

        for segment in segments:
            speaker_id = segment.speaker_id
            if not speaker_id:
                continue
            counts[speaker_id] = counts.get(speaker_id, 0) + 1
            durations[speaker_id] = durations.get(speaker_id, 0.0) + (
                segment.end_time - segment.start_time
            )
            words[speaker_id] = words.get(speaker_id, 0) + len(segment.words)

        return tuple(
            SpeakerSummary(
                speaker_id=speaker_id,
                speaker_label=SpeakerRegistry.label_for(speaker_id) or speaker_id,
                segment_count=counts[speaker_id],
                speaking_time_s=durations[speaker_id],
                word_count=words[speaker_id],
            )
            for speaker_id in registry.ordered_ids
            if speaker_id in counts
        )


__all__ = [
    "AlignmentService",
    "SpeakerRegistry",
    "covered_seconds",
    "interval_overlap_s",
    "merge_ranges",
    "simultaneous_seconds",
]
