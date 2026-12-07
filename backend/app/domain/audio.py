"""Pure audio domain models.

No I/O and no framework imports: these objects are what the preprocessor returns,
what the future pipeline stores as JSONB, and what tests assert on.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

SILENCE_FLOOR_DBFS = -120.0


def clamp_dbfs(value: float) -> float:
    """Clamp a dBFS value into a JSON-safe range (no -inf, no NaN)."""
    if value != value:  # NaN
        return SILENCE_FLOOR_DBFS
    return round(max(SILENCE_FLOOR_DBFS, min(0.0, value)), 2)


def round3(value: float) -> float:
    if value != value:  # NaN
        return 0.0
    return round(value, 3)


@dataclass(frozen=True, slots=True)
class AudioFormatInfo:
    """What ffprobe reports about the actual container and stream."""

    container: str
    codec: str
    sample_rate: int
    channels: int
    duration_s: float
    bit_rate: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "container": self.container,
            "codec": self.codec,
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "duration_s": round3(self.duration_s),
            "bit_rate": self.bit_rate,
        }


@dataclass(frozen=True, slots=True)
class AudioQualityReport:
    """Signal measurements taken with Librosa on the normalized audio."""

    duration_s: float
    peak_dbfs: float
    rms_dbfs: float
    silence_ratio: float
    clipping_ratio: float
    dc_offset: float
    is_empty: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "duration_s": round3(self.duration_s),
            "peak_dbfs": clamp_dbfs(self.peak_dbfs),
            "rms_dbfs": clamp_dbfs(self.rms_dbfs),
            "silence_ratio": round3(self.silence_ratio),
            "clipping_ratio": round3(self.clipping_ratio),
            "dc_offset": round3(self.dc_offset),
            "is_empty": self.is_empty,
        }


@dataclass(frozen=True, slots=True)
class OriginalFileInfo:
    """Identity of the uploaded recording, before processing."""

    filename: str
    extension: str
    declared_mime_type: str | None
    size_bytes: int
    sha256: str
    format: AudioFormatInfo

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "extension": self.extension,
            "declared_mime_type": self.declared_mime_type,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "format": self.format.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class PreprocessingOptions:
    """Knobs for :class:`app.ml.preprocessing.AudioPreprocessor`.

    Defaults are the ones the pipeline uses: 16 kHz mono, peak-safe normalization
    to -1 dBFS, noise reduction off (it can hurt ASR on clean audio).
    """

    target_sample_rate: int = 16000
    target_channels: int = 1
    normalize: bool = True
    target_peak_dbfs: float = -1.0
    max_gain_db: float = 20.0
    noise_reduction: bool = False
    noise_reduction_db: float = 12.0
    noise_floor_dbfs: float = -40.0
    min_duration_s: float = 1.0
    short_duration_s: float = 10.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_sample_rate": self.target_sample_rate,
            "target_channels": self.target_channels,
            "normalize": self.normalize,
            "target_peak_dbfs": self.target_peak_dbfs,
            "max_gain_db": self.max_gain_db,
            "noise_reduction": self.noise_reduction,
            "noise_reduction_db": self.noise_reduction_db,
            "noise_floor_dbfs": self.noise_floor_dbfs,
            "min_duration_s": self.min_duration_s,
            "short_duration_s": self.short_duration_s,
        }


@dataclass(frozen=True, slots=True)
class PreprocessingResult:
    """Everything the next pipeline stage needs, plus provenance."""

    original: OriginalFileInfo
    processed_path: Path
    sample_rate: int
    channels: int
    duration_s: float
    processing_time_s: float
    warnings: tuple[str, ...]
    quality: AudioQualityReport
    applied_filters: tuple[str, ...]
    gain_applied_db: float
    processed_size_bytes: int
    processed_sha256: str

    def with_warnings(self, extra: tuple[str, ...]) -> PreprocessingResult:
        """Return a copy with additional warnings (frozen model)."""
        if not extra:
            return self
        return replace(self, warnings=(*self.warnings, *extra))

    def to_dict(self) -> dict[str, Any]:
        return {
            "original": self.original.to_dict(),
            "processed_path": str(self.processed_path),
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "duration_s": round3(self.duration_s),
            "processing_time_s": round3(self.processing_time_s),
            "warnings": list(self.warnings),
            "quality": self.quality.to_dict(),
            "applied_filters": list(self.applied_filters),
            "gain_applied_db": round3(self.gain_applied_db),
            "processed_size_bytes": self.processed_size_bytes,
            "processed_sha256": self.processed_sha256,
        }
