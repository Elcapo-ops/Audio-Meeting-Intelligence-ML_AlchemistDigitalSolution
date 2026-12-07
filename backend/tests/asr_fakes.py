"""Fakes and helpers for ASR tests.

These replace Faster-Whisper only, not our own code: the transcriber, registry,
repository and service are the real implementations under test.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from app.core.config import Settings
from app.ml.asr import WhisperTranscriber
from app.ml.registry import WhisperModelRegistry


def make_settings(**overrides: Any) -> Settings:
    """Test settings with CPU inference, independent of the host's GPU."""
    values: dict[str, Any] = {
        "app_env": "test",
        "log_json": False,
        "asr_device": "cpu",
        "asr_compute_type": "int8",
        "asr_beam_size": 5,
        "asr_vad_filter": True,
        "asr_word_timestamps": False,
        "asr_cpu_threads": 2,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def write_wav(
    path: Path,
    *,
    sample_rate: int = 16_000,
    channels: int = 1,
    seconds: float = 1.0,
) -> Path:
    """Write a quiet sine wave so the file is real, decodable audio."""
    samples = np.linspace(0, seconds, int(sample_rate * seconds), endpoint=False)
    tone = (0.1 * np.sin(2 * np.pi * 440 * samples)).astype(np.float32)
    data = tone if channels == 1 else np.stack([tone] * channels, axis=1)
    sf.write(str(path), data, sample_rate, subtype="PCM_16")
    return path


@dataclass
class FakeWord:
    start: float
    end: float
    word: str
    probability: float | None = None


@dataclass
class FakeSegment:
    id: int
    start: float
    end: float
    text: str
    avg_logprob: float | None = -0.25
    no_speech_prob: float | None = 0.01
    compression_ratio: float | None = 1.1
    temperature: float | None = 0.0
    words: list[FakeWord] | None = None


@dataclass
class FakeInfo:
    language: str = "en"
    language_probability: float | None = 0.98
    duration: float = 12.0
    duration_after_vad: float | None = 10.5
    all_language_probs: list[tuple[str, float]] = field(
        default_factory=lambda: [("en", 0.98), ("de", 0.010), ("fr", 0.005)]
    )


class FakeModel:
    """Stands in for ``faster_whisper.WhisperModel``."""

    def __init__(
        self,
        *,
        segments: list[FakeSegment] | None = None,
        info: FakeInfo | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.segments = segments if segments is not None else DEFAULT_SEGMENTS
        self.info = info or FakeInfo()
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def transcribe(self, audio: object, **kwargs: Any) -> tuple[object, FakeInfo]:
        self.calls.append({"audio": audio, **kwargs})
        if self.error is not None:
            raise self.error
        return iter(list(self.segments)), self.info


DEFAULT_SEGMENTS = [
    FakeSegment(
        id=0,
        start=0.0,
        end=5.44,
        text=" Hello. This is a short test recording.",
        words=[
            FakeWord(0.0, 0.3, " Hello", 0.92),
            FakeWord(0.32, 0.7, " This", 0.88),
        ],
    ),
    FakeSegment(
        id=1,
        start=6.48,
        end=10.0,
        text=" We review the quarterly budget.",
        avg_logprob=-0.5,
        no_speech_prob=0.002,
    ),
]


def make_transcriber(
    *,
    model: FakeModel | None = None,
    settings: Settings | None = None,
) -> tuple[WhisperTranscriber, FakeModel, list[Any], WhisperModelRegistry]:
    """Wire the real transcriber to a fake model factory."""
    settings = settings or make_settings()
    fake = model or FakeModel()
    specs: list[Any] = []

    def factory(spec: Any) -> FakeModel:
        specs.append(spec)
        return fake

    registry = WhisperModelRegistry(settings, model_factory=factory)
    return WhisperTranscriber(settings, registry=registry), fake, specs, registry
