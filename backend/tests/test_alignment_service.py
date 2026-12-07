"""Alignment behaviour: boundaries, overlaps, gaps and ambiguous evidence."""

from __future__ import annotations

import pytest

from app.domain.alignment import (
    ATTRIBUTION_NONE,
    ATTRIBUTION_SEGMENT,
    ATTRIBUTION_WORD,
    REASON_AMBIGUOUS,
    REASON_INSUFFICIENT_OVERLAP,
    REASON_UNKNOWN_SPEAKER,
    AlignmentOptions,
)
from app.domain.speakers import SpeakerInterval
from app.domain.transcript import TranscriptSegment, TranscriptWord
from app.services.alignment import AlignmentService


def turn(speaker: str | None, start: float, end: float) -> SpeakerInterval:
    return SpeakerInterval(start_time=start, end_time=end, speaker=speaker)


def segment(
    start: float,
    end: float,
    text: str = " Hello.",
    *,
    words: tuple[TranscriptWord, ...] = (),
    confidence: float | None = 0.82,
    segment_id: int | None = None,
) -> TranscriptSegment:
    return TranscriptSegment(
        start_time=start,
        end_time=end,
        text=text,
        confidence=confidence,
        language="en",
        segment_id=segment_id,
        words=words,
    )


def word(start: float, end: float, text: str) -> TranscriptWord:
    return TranscriptWord(start_time=start, end_time=end, text=text, confidence=0.9)


@pytest.fixture()
def service() -> AlignmentService:
    return AlignmentService()


def test_segment_level_assignment_from_dominant_overlap(service):
    segments = [segment(0.5, 2.5, " We should complete the project next week.")]
    intervals = [turn("SPEAKER_00", 0.0, 2.0), turn("SPEAKER_01", 2.0, 4.0)]

    result = service.align(segments, intervals)
    aligned = result.segments[0]

    assert aligned.speaker_id == "speaker_1"
    assert aligned.speaker_label == "Speaker 1"
    assert aligned.attribution == ATTRIBUTION_SEGMENT
    assert aligned.unassigned_reason is None
    assert aligned.confidence == pytest.approx(0.75)
    assert aligned.overlap.has_overlap is False
    assert aligned.overlap.speaker_ids == ("speaker_1", "speaker_2")


def test_transcription_content_and_timestamps_are_never_modified(service):
    original = " We should  complete the project next week.  "
    segments = [segment(1.234, 3.456, original, confidence=0.5123, segment_id=7)]

    aligned = service.align(segments, [turn("A", 0.0, 5.0)]).segments[0]

    assert aligned.text == original
    assert aligned.start_time == 1.234
    assert aligned.end_time == 3.456
    assert aligned.asr_confidence == 0.5123
    assert aligned.segment_id == 7


def test_ambiguous_split_is_not_assigned(service):
    segments = [segment(1.0, 3.0)]
    intervals = [turn("A", 0.0, 2.0), turn("B", 2.0, 4.0)]

    result = service.align(segments, intervals)
    aligned = result.segments[0]

    assert aligned.speaker_id is None
    assert aligned.speaker_label is None
    assert aligned.confidence is None
    assert aligned.attribution == ATTRIBUTION_NONE
    assert aligned.unassigned_reason == REASON_AMBIGUOUS
    assert result.metrics.ambiguous_segment_count == 1


def test_clear_lead_within_margin_is_assigned(service):
    # 2.4 s vs 1.6 s over 4 s -> 0.2 lead, above the 0.15 margin.
    segments = [segment(0.0, 4.0)]
    intervals = [turn("A", 0.0, 2.4), turn("B", 2.4, 6.0)]

    aligned = service.align(segments, intervals).segments[0]

    assert aligned.speaker_id == "speaker_1"
    assert aligned.confidence == pytest.approx(0.6)


def test_narrow_lead_is_ambiguous(service):
    # 2.2 s vs 1.8 s over 4 s -> 0.1 lead, below the 0.15 margin.
    segments = [segment(0.0, 4.0)]
    intervals = [turn("A", 0.0, 2.2), turn("B", 2.2, 6.0)]

    aligned = service.align(segments, intervals).segments[0]

    assert aligned.speaker_id is None
    assert aligned.unassigned_reason == REASON_AMBIGUOUS


def test_gap_in_diarization_is_insufficient_overlap(service):
    segments = [segment(5.0, 7.0)]
    intervals = [turn("A", 0.0, 2.0)]

    aligned = service.align(segments, intervals).segments[0]

    assert aligned.speaker_id is None
    assert aligned.unassigned_reason == REASON_INSUFFICIENT_OVERLAP
    assert aligned.confidence is None


def test_coverage_below_threshold_is_not_assigned(service):
    # 1.5 s of 4 s = 0.375, below the default 0.5.
    segments = [segment(0.0, 4.0)]
    intervals = [turn("A", 0.0, 1.5)]

    aligned = service.align(segments, intervals).segments[0]

    assert aligned.speaker_id is None
    assert aligned.unassigned_reason == REASON_INSUFFICIENT_OVERLAP


def test_coverage_threshold_is_configurable(service):
    segments = [segment(0.0, 4.0)]
    intervals = [turn("A", 0.0, 1.5)]

    aligned = service.align(
        segments, intervals, options=AlignmentOptions(min_coverage=0.3)
    ).segments[0]

    assert aligned.speaker_id == "speaker_1"
    assert aligned.confidence == pytest.approx(0.375)


def test_touching_turn_boundary_yields_no_overlap(service):
    segments = [segment(2.0, 4.0)]
    intervals = [turn("A", 0.0, 2.0)]

    aligned = service.align(segments, intervals).segments[0]

    assert aligned.speaker_id is None
    assert aligned.overlap.speaker_ids == ()


def test_exact_span_match_has_full_confidence(service):
    aligned = service.align(
        [segment(0.0, 2.0)], [turn("A", 0.0, 2.0)]
    ).segments[0]

    assert aligned.speaker_id == "speaker_1"
    assert aligned.confidence == pytest.approx(1.0)


def test_unknown_speaker_is_reported_not_guessed(service):
    segments = [segment(0.2, 1.8)]
    intervals = [turn(None, 0.0, 2.0)]

    aligned = service.align(segments, intervals).segments[0]

    assert aligned.speaker_id is None
    assert aligned.speaker_label is None
    assert aligned.unassigned_reason == REASON_UNKNOWN_SPEAKER
    assert aligned.attribution == ATTRIBUTION_NONE


def test_overlapping_speakers_are_reported_and_the_winner_kept(service):
    segments = [segment(0.0, 4.0)]
    intervals = [turn("A", 0.0, 3.0), turn("B", 2.0, 4.0)]

    aligned = service.align(segments, intervals).segments[0]

    assert aligned.speaker_id == "speaker_1"
    assert aligned.overlap.has_overlap is True
    assert aligned.overlap.overlap_time_s == pytest.approx(1.0)
    assert aligned.overlap.speaker_ids == ("speaker_1", "speaker_2")


def test_overlap_metadata_is_clipped_to_the_segment(service):
    segments = [segment(0.0, 6.0)]
    intervals = [turn("A", 0.0, 10.0), turn("B", 5.0, 10.0)]

    aligned = service.align(segments, intervals).segments[0]

    assert aligned.overlap.overlap_time_s == pytest.approx(1.0)


def test_word_level_alignment_resolves_a_segment_level_tie(service):
    segments = [
        segment(
            0.0,
            4.0,
            " first second",
            words=(word(0.0, 1.9, " first"), word(2.1, 3.0, " second")),
        )
    ]
    intervals = [turn("A", 0.0, 2.0), turn("B", 2.0, 4.0)]

    aligned = service.align(segments, intervals).segments[0]

    assert [w.speaker_id for w in aligned.words] == ["speaker_1", "speaker_2"]
    assert aligned.attribution == ATTRIBUTION_WORD
    assert aligned.speaker_id == "speaker_1"
    assert aligned.words[0].confidence == pytest.approx(1.0)


def test_word_without_speech_is_unassigned_but_segment_still_attributed(service):
    segments = [
        segment(
            0.0,
            2.0,
            " a b",
            words=(word(0.0, 1.4, " a"), word(1.7, 1.95, " b")),
        )
    ]
    intervals = [turn("A", 0.0, 1.5)]

    aligned = service.align(segments, intervals).segments[0]

    assert aligned.words[0].speaker_id == "speaker_1"
    assert aligned.words[1].speaker_id is None
    assert aligned.words[1].unassigned_reason == REASON_INSUFFICIENT_OVERLAP
    assert aligned.speaker_id == "speaker_1"


def test_words_are_the_evidence_but_segment_falls_back_when_none_match(service):
    segments = [
        segment(
            0.0,
            4.0,
            " a b",
            words=(word(3.2, 3.4, " a"), word(3.6, 3.8, " b")),
        )
    ]
    intervals = [turn("A", 0.0, 3.0)]

    aligned = service.align(segments, intervals).segments[0]

    assert all(item.speaker_id is None for item in aligned.words)
    assert aligned.speaker_id == "speaker_1"
    assert aligned.attribution == ATTRIBUTION_SEGMENT


def test_use_words_false_forces_segment_level(service):
    segments = [
        segment(
            0.0,
            4.0,
            " a b",
            words=(word(0.0, 1.9, " a"), word(2.1, 3.0, " b")),
        )
    ]
    intervals = [turn("A", 0.0, 4.0)]

    aligned = service.align(
        segments, intervals, options=AlignmentOptions(use_words=False)
    ).segments[0]

    assert aligned.attribution == ATTRIBUTION_SEGMENT
    assert aligned.words == ()


def test_segments_are_returned_in_chronological_order(service):
    segments = [segment(6.0, 8.0, " second"), segment(0.0, 2.0, " first")]
    intervals = [turn("A", 0.0, 2.0), turn("B", 6.0, 8.0)]

    result = service.align(segments, intervals)

    assert [item.text for item in result.segments] == [" first", " second"]
    assert [item.start_time for item in result.segments] == [0.0, 6.0]
    assert result.text == "first second"


def test_speaker_labels_are_stable_across_segments(service):
    segments = [segment(0.0, 2.0), segment(2.0, 4.0), segment(4.0, 6.0)]
    intervals = [
        turn("SPEAKER_01", 2.0, 4.0),
        turn("SPEAKER_00", 0.0, 2.0),
        turn("SPEAKER_01", 4.0, 6.0),
    ]

    result = service.align(segments, intervals)

    assert [item.speaker_id for item in result.segments] == [
        "speaker_1",
        "speaker_2",
        "speaker_2",
    ]
    assert [item.speaker_label for item in result.segments] == [
        "Speaker 1",
        "Speaker 2",
        "Speaker 2",
    ]


def test_summary_totals_per_speaker(service):
    segments = [segment(0.0, 2.0), segment(2.0, 5.0), segment(5.0, 6.0)]
    intervals = [turn("A", 0.0, 2.0), turn("A", 2.0, 5.0), turn("B", 5.0, 6.0)]

    result = service.align(segments, intervals)
    by_id = {item.speaker_id: item for item in result.speakers}

    assert by_id["speaker_1"].segment_count == 2
    assert by_id["speaker_1"].speaking_time_s == pytest.approx(5.0)
    assert by_id["speaker_2"].speaking_time_s == pytest.approx(1.0)
    assert result.metrics.speaker_count == 2


def test_no_intervals_leaves_every_segment_unassigned(service):
    segments = [segment(0.0, 2.0), segment(2.0, 4.0)]

    result = service.align(segments, [])

    assert all(item.speaker_id is None for item in result.segments)
    assert all(item.unassigned_reason == REASON_INSUFFICIENT_OVERLAP for item in result.segments)
    assert result.speakers == ()
    assert result.metrics.unassigned_segment_count == 2


def test_metrics_account_for_every_segment(service):
    segments = [segment(0.0, 2.0), segment(2.0, 4.0), segment(4.0, 6.0), segment(8.0, 9.0)]
    intervals = [
        turn("A", 0.0, 2.0),
        turn("A", 2.0, 2.5),
        turn("B", 3.5, 4.0),
        turn(None, 4.0, 6.0),
    ]

    metrics = service.align(segments, intervals).metrics

    assert metrics.segment_count == 4
    assert metrics.aligned_segment_count == 1
    assert metrics.ambiguous_segment_count == 1
    assert metrics.unknown_segment_count == 1
    assert metrics.unassigned_segment_count == 1
    assert (
        metrics.aligned_segment_count
        + metrics.ambiguous_segment_count
        + metrics.unknown_segment_count
        + metrics.unassigned_segment_count
        == metrics.segment_count
    )
    assert metrics.alignment_time_s >= 0.0
