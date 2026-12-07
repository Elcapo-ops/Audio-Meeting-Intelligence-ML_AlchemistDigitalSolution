"""Interfaces the pipeline consumes.

Keeping these as protocols means the pipeline and the API depend on behaviour, not
on Faster-Whisper or Pyannote, so tests substitute fakes and future model swaps
do not ripple through callers.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol, runtime_checkable

from app.domain.transcript import ProgressEvent, TranscriptionResult

ProgressCallback = Callable[[ProgressEvent], None]


@runtime_checkable
class Transcriber(Protocol):
    """Turns a preprocessed 16 kHz mono WAV into timestamped segments."""

    def transcribe(
        self,
        audio_path: Path | str,
        *,
        language: str | None = None,
        progress: ProgressCallback | None = None,
    ) -> TranscriptionResult: ...
