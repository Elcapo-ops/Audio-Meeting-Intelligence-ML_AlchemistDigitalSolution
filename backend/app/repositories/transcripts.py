"""Persistence of transcription results, behind a repository protocol.

The service depends on :class:`TranscriptRepository`, so swapping the local JSON
store for a PostgreSQL/Supabase adapter later does not touch callers. Until the
database module exists, transcripts live next to the recording they describe:

    <recordings>/<recording_id>/transcription.json
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Protocol

import structlog

from app.storage.originals import validate_recording_id

_log = structlog.get_logger("app.repositories.transcripts")

TRANSCRIPT_FILENAME = "transcription.json"


class TranscriptRepository(Protocol):
    def save(self, recording_id: str, payload: dict[str, Any]) -> Path: ...

    def get(self, recording_id: str) -> dict[str, Any] | None: ...


class LocalTranscriptRepository:
    """Atomic JSON persistence under ``<recordings>/<recording_id>``."""

    def __init__(self, recordings_root: Path | str) -> None:
        self._root = Path(recordings_root)

    @property
    def root(self) -> Path:
        return self._root

    def path_for(self, recording_id: str) -> Path:
        return self._root / validate_recording_id(recording_id) / TRANSCRIPT_FILENAME

    def save(self, recording_id: str, payload: dict[str, Any]) -> Path:
        destination = self.path_for(recording_id)
        destination.parent.mkdir(parents=True, exist_ok=True)

        # Write then replace, so a crash never leaves a half-written transcript.
        partial = destination.with_name(f"{destination.name}.part")
        partial.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False),
            encoding="utf-8",
        )
        os.replace(partial, destination)

        _log.info(
            "transcript.persisted",
            recording_id=recording_id,
            path=str(destination),
            segments=len(payload.get("segments", ())),
        )
        return destination

    def get(self, recording_id: str) -> dict[str, Any] | None:
        path = self.path_for(recording_id)
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
