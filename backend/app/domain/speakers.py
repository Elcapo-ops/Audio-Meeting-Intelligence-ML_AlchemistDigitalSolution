"""Speaker intervals used by alignment.

Diarization output ("who spoke when") is represented as anonymous, meeting-local
labels such as ``SPEAKER_00`` or ``speaker_1``. Interval labels are not names:
nothing here or downstream can identify a real person.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

# Labels that mean "no identified speaker". They are kept as evidence (the audio
# is speech) but must never be turned into a Speaker 1/2/... attribution.
UNKNOWN_SPEAKER_KEYS = frozenset(
    {"", "unknown", "unknown speaker", "unidentified", "unassigned", "none", "null"}
)


def is_unknown_speaker(speaker: object) -> bool:
    if speaker is None:
        return True
    return str(speaker).strip().lower() in UNKNOWN_SPEAKER_KEYS


def _as_finite_float(value: object, field: str) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{field} must be finite, got {number!r}")
    return number


@dataclass(frozen=True, slots=True)
class SpeakerInterval:
    """One diarization turn: ``speaker`` was active from start to end."""

    start_time: float
    end_time: float
    speaker: str | None

    def __post_init__(self) -> None:
        if not math.isfinite(self.start_time) or not math.isfinite(self.end_time):
            raise ValueError("speaker interval timestamps must be finite")
        if self.end_time <= self.start_time:
            raise ValueError(
                f"speaker interval must have end_time > start_time "
                f"({self.start_time} -> {self.end_time})"
            )

    @property
    def duration_s(self) -> float:
        return self.end_time - self.start_time

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> SpeakerInterval:
        """Accept diarization-style keys (speaker/label, start/start_time)."""
        speaker = payload.get("speaker", payload.get("speaker_id", payload.get("label")))
        start = payload.get("start_time", payload.get("start"))
        end = payload.get("end_time", payload.get("end"))
        if start is None or end is None:
            raise ValueError(f"speaker interval needs start and end: {payload!r}")
        return cls(
            start_time=_as_finite_float(start, "start"),
            end_time=_as_finite_float(end, "end"),
            speaker=None if speaker is None else str(speaker),
        )
