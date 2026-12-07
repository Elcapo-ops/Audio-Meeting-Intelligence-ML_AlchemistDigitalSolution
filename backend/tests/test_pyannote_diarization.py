"""Pyannote diarization backend tests (no model download, no HF token).

The real pipeline needs a Hugging Face token and accepted model terms, so
inference itself cannot run here. These tests cover everything around it:
configuration resolution, the annotation -> SpeakerInterval conversion for both
pyannote 3.x (Annotation) and 4.x (DiarizeOutput) return types, and the warning
for an empty result.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from app.core.config import Settings
from app.core.errors import ConfigurationError
from app.services.diarization import (
    PyannoteDiarizer,
    UnconfiguredDiarizer,
    resolve_diarizer,
)


class _Segment:
    def __init__(self, start: float, end: float) -> None:
        self.start = start
        self.end = end


class _Annotation:
    def itertracks(self, yield_label: bool = False):
        yield _Segment(0.0, 2.5), None, "SPEAKER_00"
        yield _Segment(2.5, 5.0), None, "SPEAKER_01"


class _DiarizeOutput:
    """pyannote.audio 4.x wrapper."""

    speaker_diarization = _Annotation()


class _FakePipeline:
    def __init__(self, output) -> None:
        self._output = output

    def __call__(self, payload: dict):
        assert payload["sample_rate"] == 16000
        assert tuple(payload["waveform"].shape) == (1, 3200)
        return self._output


def _write_audio(path: Path) -> Path:
    """Write the 0.2 s, 16 kHz mono silence the fake pipelines expect."""
    sf.write(path, np.zeros(3200, dtype="float32"), 16000)
    return path


class _EmptyAnnotation:
    def itertracks(self, yield_label: bool = False):
        return iter(())


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, app_env="test", **overrides)


def test_resolution_requires_a_token_for_pyannote() -> None:
    with pytest.raises(ConfigurationError, match="SAMCI_HF_TOKEN"):
        resolve_diarizer(_settings(diarization_backend="pyannote", hf_token=None))


def test_resolution_returns_pyannote_when_configured() -> None:
    diarizer = resolve_diarizer(
        _settings(diarization_backend="pyannote", hf_token="hf_test_token")
    )
    assert isinstance(diarizer, PyannoteDiarizer)
    assert diarizer.backend == "pyannote"
    assert diarizer.model == "pyannote/speaker-diarization-3.1"


def test_default_resolution_stays_unconfigured() -> None:
    assert isinstance(resolve_diarizer(_settings()), UnconfiguredDiarizer)


def test_annotation_is_converted_to_speaker_intervals(tmp_path: Path) -> None:
    audio = _write_audio(tmp_path / "meeting.wav")
    diarizer = PyannoteDiarizer(
        model="pyannote/speaker-diarization-3.1",
        token="hf_test_token",
        pipeline=_FakePipeline(_Annotation()),
    )

    result = diarizer.diarize(audio)

    assert result.backend == "pyannote"
    assert result.warnings == ()
    assert [
        (interval.start_time, interval.end_time, interval.speaker)
        for interval in result.intervals
    ] == [
        (0.0, 2.5, "SPEAKER_00"),
        (2.5, 5.0, "SPEAKER_01"),
    ]


def test_pyannote4_diarize_output_wrapper_is_supported(tmp_path: Path) -> None:
    audio = _write_audio(tmp_path / "meeting.wav")
    diarizer = PyannoteDiarizer(
        model="pyannote/speaker-diarization-3.1",
        token="hf_test_token",
        pipeline=_FakePipeline(_DiarizeOutput()),
    )

    result = diarizer.diarize(audio)

    assert len(result.intervals) == 2
    assert result.intervals[0].speaker == "SPEAKER_00"


def test_empty_diarization_is_reported_as_a_warning(tmp_path: Path) -> None:
    audio = _write_audio(tmp_path / "meeting.wav")
    diarizer = PyannoteDiarizer(
        model="pyannote/speaker-diarization-3.1",
        token="hf_test_token",
        pipeline=_FakePipeline(_EmptyAnnotation()),
    )

    result = diarizer.diarize(audio)

    assert result.intervals == ()
    assert "no speaker intervals" in result.warnings[0].lower()
