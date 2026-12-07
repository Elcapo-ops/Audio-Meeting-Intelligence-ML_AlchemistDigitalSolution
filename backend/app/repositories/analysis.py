"""Persistence of the per-meeting analysis document.

``analysis.json`` holds exactly what ``GET /api/meetings/{id}`` returns below the
meeting metadata: transcript segments enriched with intent and sentiment, speaker
statistics, the sentiment timeline and per-stage metrics. Keeping it as one
artifact means the detail endpoint never re-runs a model.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Protocol

import structlog

from app.storage.originals import validate_recording_id

_log = structlog.get_logger("app.repositories.analysis")

ANALYSIS_FILENAME = "analysis.json"


class AnalysisRepository(Protocol):
    def save(self, recording_id: str, payload: dict[str, Any]) -> Path: ...

    def get(self, recording_id: str) -> dict[str, Any] | None: ...


class LocalAnalysisRepository:
    """Atomic JSON under ``<recordings>/<recording_id>/analysis.json``."""

    def __init__(self, recordings_root: Path | str) -> None:
        self._root = Path(recordings_root)

    @property
    def root(self) -> Path:
        return self._root

    def path_for(self, recording_id: str) -> Path:
        return self._root / validate_recording_id(recording_id) / ANALYSIS_FILENAME

    def save(self, recording_id: str, payload: dict[str, Any]) -> Path:
        destination = self.path_for(recording_id)
        destination.parent.mkdir(parents=True, exist_ok=True)
        partial = destination.with_name(f"{destination.name}.part")
        partial.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False),
            encoding="utf-8",
        )
        os.replace(partial, destination)
        _log.info("analysis.persisted", recording_id=recording_id, path=str(destination))
        return destination

    def get(self, recording_id: str) -> dict[str, Any] | None:
        path = self.path_for(recording_id)
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
