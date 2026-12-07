"""Persistence of meeting records (history + processing state).

One JSON document per meeting::

    <data_dir>/meetings/<meeting_id>/meeting.json

The protocol is deliberately small so a database adapter can replace the local
store without touching services. Two operations carry concurrency semantics:

* ``find_active_by_sha256`` lets the upload service refuse to queue the same
  audio twice while it is pending, queued or being processed.
* ``claim`` performs the queued -> processing transition. It is atomic within a
  process (guarded by a lock) and rejects a second claim while a job is running.
  A multi-process deployment must back this with a database transaction
  (``UPDATE ... WHERE status <> 'processing'``); the signature stays the same.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol

import structlog

from app.core.config import Settings
from app.domain.meeting import (
    ACTIVE_STATUSES,
    MeetingRecord,
    MeetingStatus,
    ProcessingStage,
    validate_meeting_id,
)

_log = structlog.get_logger("app.repositories.meetings")

MEETING_FILENAME = "meeting.json"

SortField = Literal["created_at", "updated_at", "filename", "duration", "status"]
SortOrder = Literal["asc", "desc"]


class MeetingRepositoryError(Exception):
    """The meeting store could not be read or written."""


class MeetingRepository(Protocol):
    def save(self, record: MeetingRecord) -> None: ...

    def get(self, meeting_id: str) -> MeetingRecord | None: ...

    def delete(self, meeting_id: str) -> bool: ...

    def list_meetings(
        self,
        *,
        search: str | None = None,
        statuses: Sequence[MeetingStatus] | None = None,
        sort: SortField = "created_at",
        order: SortOrder = "desc",
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[MeetingRecord], int]: ...

    def find_active_by_sha256(self, sha256: str) -> MeetingRecord | None: ...

    def claim(
        self, meeting_id: str, *, max_attempts: int, now: datetime | None = None
    ) -> MeetingRecord | None: ...


def resolve_meeting_repository(settings: Settings) -> MeetingRepository:
    """Pick PostgreSQL when ``SAMCI_DATABASE_URL`` is set, else local JSON files.

    The PostgreSQL table is created on first use so a fresh Supabase database
    works without running a separate migration step.
    """
    dsn = (settings.database_url or "").strip()
    if not dsn:
        return LocalMeetingRepository(Path(settings.data_dir) / "meetings")

    from app.repositories.postgres_meetings import PostgresMeetingRepository

    repository = PostgresMeetingRepository(
        database_url=dsn, table=settings.postgres_table
    )
    repository.ensure_schema()
    return repository


def _sort_key(record: MeetingRecord, field: SortField) -> Any:
    if field == "filename":
        return record.filename.casefold()
    if field == "duration":
        return record.duration_s if record.duration_s is not None else -1.0
    if field == "status":
        return record.status.value
    if field == "updated_at":
        return record.updated_at
    return record.created_at


class LocalMeetingRepository:
    """Atomic JSON store for meeting records."""

    def __init__(self, root: Path | str) -> None:
        self._root = Path(root)
        # Guards the read-modify-write in :meth:`claim` for this process.
        self._lock = threading.Lock()

    @property
    def root(self) -> Path:
        return self._root

    def path_for(self, meeting_id: str) -> Path:
        return self._root / validate_meeting_id(meeting_id) / MEETING_FILENAME

    # -- single record -----------------------------------------------------

    def save(self, record: MeetingRecord) -> None:
        destination = self.path_for(record.meeting_id)
        destination.parent.mkdir(parents=True, exist_ok=True)
        partial = destination.with_name(f"{destination.name}.{os.getpid()}.part")
        try:
            partial.write_text(
                json.dumps(record.to_dict(), indent=2, ensure_ascii=False, allow_nan=False),
                encoding="utf-8",
            )
            os.replace(partial, destination)
        except OSError as exc:
            raise MeetingRepositoryError(
                f"could not write meeting {record.meeting_id!r}: {exc}"
            ) from exc

    def get(self, meeting_id: str) -> MeetingRecord | None:
        path = self.path_for(meeting_id)
        if not path.is_file():
            return None
        try:
            return MeetingRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise MeetingRepositoryError(
                f"could not read meeting {meeting_id!r}: {exc}"
            ) from exc

    def delete(self, meeting_id: str) -> bool:
        with self._lock:
            directory = self.path_for(meeting_id).parent
            if not directory.is_dir():
                return False
            for path in directory.iterdir():
                path.unlink(missing_ok=True)
            directory.rmdir()
            return True

    # -- queries -----------------------------------------------------------

    def _records(self) -> Iterable[MeetingRecord]:
        if not self._root.is_dir():
            return []
        records: list[MeetingRecord] = []
        for path in self._root.glob(f"*/{MEETING_FILENAME}"):
            try:
                records.append(
                    MeetingRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))
                )
            except (OSError, ValueError, KeyError, TypeError) as exc:
                _log.warning("meeting.read_failed", path=str(path), error=str(exc))
        return records

    def list_meetings(
        self,
        *,
        search: str | None = None,
        statuses: Sequence[MeetingStatus] | None = None,
        sort: SortField = "created_at",
        order: SortOrder = "desc",
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[MeetingRecord], int]:
        records = list(self._records())

        if statuses:
            allowed = set(statuses)
            records = [record for record in records if record.status in allowed]

        if search:
            needle = search.strip().casefold()
            if needle:
                records = [
                    record
                    for record in records
                    if needle in record.filename.casefold()
                    or needle in (record.title or "").casefold()
                    or needle in record.meeting_id.casefold()
                ]

        # Stable secondary key keeps pagination deterministic across requests.
        records.sort(key=lambda record: _sort_key(record, sort), reverse=order == "desc")
        total = len(records)
        return records[offset : offset + limit], total

    def find_active_by_sha256(self, sha256: str) -> MeetingRecord | None:
        if not sha256:
            return None
        matches = [
            record
            for record in self._records()
            if record.sha256 == sha256 and record.status in ACTIVE_STATUSES
        ]
        if not matches:
            return None
        return max(matches, key=lambda record: record.created_at)

    # -- transitions -------------------------------------------------------

    def claim(
        self, meeting_id: str, *, max_attempts: int, now: datetime | None = None
    ) -> MeetingRecord | None:
        """Move a queued (or retryable failed) meeting into ``processing``."""
        with self._lock:
            record = self.get(meeting_id)
            if record is None:
                return None
            if record.status in (MeetingStatus.COMPLETED, MeetingStatus.PROCESSING):
                return None
            if record.status is MeetingStatus.FAILED and record.attempts >= max_attempts:
                return None

            claimed = record.advance(
                status=MeetingStatus.PROCESSING,
                stage=ProcessingStage.PREPROCESSING,
                progress=1,
                attempts=record.attempts + 1,
                error=None,
                started_at=record.started_at or (now or datetime.now(UTC)),
            )
            self.save(claimed)
            return claimed
