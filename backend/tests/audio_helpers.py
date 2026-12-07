"""Audio fixture generation shared by the test modules.

Tones are synthesised with NumPy/SoundFile; MP3/M4A are produced by the real
FFmpeg binary. Nothing binary is committed to the repository.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf
from app.ml.media import FFmpegBinaries


def write_tone(
    path: Path,
    *,
    seconds: float = 3.0,
    sample_rate: int = 44_100,
    frequency: float = 440.0,
    amplitude: float = 0.25,
    channels: int = 2,
) -> Path:
    """Write a sine tone whose peak level is ``amplitude`` (0..1)."""
    t = np.linspace(0.0, seconds, int(sample_rate * seconds), endpoint=False, dtype=np.float32)
    wave = (amplitude * np.sin(2.0 * np.pi * frequency * t)).astype(np.float32)
    data = wave if channels == 1 else np.repeat(wave[:, np.newaxis], channels, axis=1)
    sf.write(str(path), data, sample_rate, subtype="PCM_16")
    return path


def write_silence(path: Path, *, seconds: float = 5.0, sample_rate: int = 16_000) -> Path:
    """Write digital silence."""
    data = np.zeros((int(sample_rate * seconds), 2), dtype=np.float32)
    sf.write(str(path), data, sample_rate, subtype="PCM_16")
    return path


def encode(binaries: FFmpegBinaries, source: Path, destination: Path, *codec_args: str) -> Path:
    """Encode a WAV into another container with real FFmpeg."""
    command = [
        str(binaries.ffmpeg),
        "-hide_banner",
        "-nostdin",
        "-loglevel", "error",
        "-y",
        "-i", str(source),
        *codec_args,
        str(destination),
    ]
    proc = subprocess.run(command, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Fixture encoding failed: {proc.stderr[-500:]}")
    return destination
