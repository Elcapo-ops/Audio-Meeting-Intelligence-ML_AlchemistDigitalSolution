"""Timeline math and speaker identity used by alignment."""

from __future__ import annotations

import pytest

from app.domain.speakers import SpeakerInterval, is_unknown_speaker
from app.services.alignment import (
    SpeakerRegistry,
    covered_seconds,
    interval_overlap_s,
    merge_ranges,
    simultaneous_seconds,
)


@pytest.mark.parametrize(
    ("a_start", "a_end", "b_start", "b_end", "expected"),
    [
        (0.0, 2.0, 1.0, 3.0, 1.0),  # partial overlap
        (0.0, 5.0, 1.0, 2.0, 1.0),  # contained
        (0.0, 1.0, 1.0, 2.0, 0.0),  # touching boundary
        (0.0, 1.0, 2.0, 3.0, 0.0),  # disjoint
        (2.0, 4.0, 0.0, 2.0, 0.0),  # interval ends exactly where the other starts
        (0.0, 2.0, 0.0, 2.0, 2.0),  # identical
    ],
)
def test_interval_overlap(a_start, a_end, b_start, b_end, expected):
    assert interval_overlap_s(a_start, a_end, b_start, b_end) == pytest.approx(expected)


def test_merge_ranges_unions_overlaps_and_adjacent_ranges():
    assert merge_ranges([(0.0, 2.0), (1.0, 3.0)]) == [(0.0, 3.0)]
    assert merge_ranges([(0.0, 1.0), (1.0, 2.0)]) == [(0.0, 2.0)]
    assert merge_ranges([(3.0, 4.0), (0.0, 1.0)]) == [(0.0, 1.0), (3.0, 4.0)]
    assert merge_ranges([(0.0, 0.0)]) == []


def test_covered_seconds_does_not_double_count():
    assert covered_seconds([(0.0, 2.0), (0.5, 1.5), (3.0, 4.0)]) == pytest.approx(3.0)


def test_simultaneous_seconds_union_of_pairwise_overlaps():
    # 0-3, 2-5, 4-6 -> overlap 2-3 and 4-5 = 2.0 s, not 1 + 1 + 0.
    assert simultaneous_seconds([(0.0, 3.0), (2.0, 5.0), (4.0, 6.0)]) == pytest.approx(2.0)
    assert simultaneous_seconds([(0.0, 2.0), (2.0, 4.0)]) == 0.0


def test_speaker_registry_numbers_by_first_appearance():
    intervals = [
        SpeakerInterval(start_time=4.0, end_time=5.0, speaker="SPEAKER_01"),
        SpeakerInterval(start_time=0.0, end_time=1.0, speaker="SPEAKER_00"),
    ]

    registry = SpeakerRegistry.from_intervals(intervals)

    assert registry.mapping == {"SPEAKER_00": "speaker_1", "SPEAKER_01": "speaker_2"}
    assert registry.id_for("SPEAKER_02") == "speaker_3"
    assert registry.ordered_ids == ("speaker_1", "speaker_2", "speaker_3")
    assert SpeakerRegistry.label_for("speaker_1") == "Speaker 1"
    assert SpeakerRegistry.label_for(None) is None


def test_speaker_registry_never_numbers_unknown_speakers():
    intervals = [
        SpeakerInterval(start_time=0.0, end_time=1.0, speaker=None),
        SpeakerInterval(start_time=1.0, end_time=2.0, speaker="unknown"),
        SpeakerInterval(start_time=2.0, end_time=3.0, speaker="SPEAKER_05"),
    ]

    registry = SpeakerRegistry.from_intervals(intervals)

    assert registry.mapping == {"SPEAKER_05": "speaker_1"}
    assert registry.id_for(None) is None
    assert registry.id_for("UNKNOWN") is None


@pytest.mark.parametrize("label", [None, "", "  ", "unknown", "UNKNOWN SPEAKER", "None"])
def test_unknown_speaker_labels(label):
    assert is_unknown_speaker(label) is True


def test_speaker_interval_validation():
    with pytest.raises(ValueError, match="end_time > start_time"):
        SpeakerInterval(start_time=1.0, end_time=1.0, speaker="A")
    with pytest.raises(ValueError, match="finite"):
        SpeakerInterval(start_time=0.0, end_time=float("inf"), speaker="A")


def test_speaker_interval_from_dict_accepts_diarization_keys():
    turn = SpeakerInterval.from_dict({"speaker": "SPEAKER_00", "start": 0.5, "end": 1.5})
    assert (turn.speaker, turn.start_time, turn.end_time) == ("SPEAKER_00", 0.5, 1.5)

    turn = SpeakerInterval.from_dict(
        {"speaker_id": "speaker_1", "start_time": 2.0, "end_time": 3.0}
    )
    assert turn.speaker == "speaker_1"

    with pytest.raises(ValueError, match="needs start and end"):
        SpeakerInterval.from_dict({"speaker": "A"})
