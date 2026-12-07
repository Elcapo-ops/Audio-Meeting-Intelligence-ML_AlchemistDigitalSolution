"""Durable storage for original recordings.

Requirement: the uploaded file must be preserved separately from the processed
artifact. This module defines the seam - :class:`OriginalStore` - plus a local
filesystem implementation. The Supabase Storage adapter plugs in at the same
protocol when credentials are configured; no caller changes.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Protocol

_RECORDING_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def validate_recording_id(recording_id: str) -> str:
    """Reject ids that could escape the storage root."""
    if not _RECORDING_ID_PATTERN.match(recording_id):
        raise ValueError(
            "recording_id must be 1-64 characters of letters, digits, '-' or '_'."
        )
    return recording_id


class OriginalStore(Protocol):
    """Where originals live. Paths are POSIX-style object keys conceptually."""

    def recording_dir(self, recording_id: str) -> Path:
        """Directory (or prefix) holding everything for one recording."""

    def save(self, source: Path, recording_id: str, extension: str) -> tuple[Path, str]:
        """Persist ``source`` and return ``(stored_path, sha256)``."""


class LocalOriginalStore:
    """Filesystem store rooted at ``settings.data_dir/recordings``.

    Layout::

        <root>/<recording_id>/original.<ext>
        <root>/<recording_id>/processed/audio.wav
        <root>/<recording_id>/preprocessing.json
    """

    def __init__(self, root: Path | str) -> None:
        self._root = Path(root)

    @property
    def root(self) -> Path:
        return self._root

    def recording_dir(self, recording_id: str) -> Path:
        return self._root / validate_recording_id(recording_id)

    def save(self, source: Path, recording_id: str, extension: str) -> tuple[Path, str]:
        directory = self.recording_dir(recording_id)
        directory.mkdir(parents=True, exist_ok=True)

        suffix = extension if extension.startswith(".") else f".{extension}"
        destination = directory / f"original{suffix.lower()}"
        partial = destination.with_name(f"{destination.name}.part")

        digest = hashlib.sha256()
        # Stream the copy so a 500 MB upload never sits in memory twice.
        with source.open("rb") as reader, partial.open("wb") as writer:
            for chunk in iter(lambda: reader.read(1024 * 1024), b""):
                writer.write(chunk)
                digest.update(chunk)
        partial.replace(destination)

        return destination, digest.hexdigest()
