"""PostgreSQL-backed meeting repository.

Implements the same :class:`~app.repositories.meetings.MeetingRepository`
protocol as the local JSON store, so the service and pipeline layers do not
change. ``SAMCI_DATABASE_URL`` selects this adapter (Supabase pooler or any
PostgreSQL >= 13); without it the local store is used.

Only ``psycopg`` (v3) is required. ``claim`` is a single conditional UPDATE, so
it stays atomic across processes (unlike the in-process lock of the JSON store).
"""

from __future__ import annotations

import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool, PoolTimeout

from app.domain.meeting import (
    MeetingRecord,
    MeetingStatus,
    ProcessingStage,
    validate_meeting_id,
)
from app.repositories.meetings import MeetingRepositoryError, SortField, SortOrder
from app.repositories.schema import meetings_table_statements, validate_table_name

_POOLS: dict[tuple[str, int], ConnectionPool] = {}
_POOLS_LOCK = threading.Lock()


def _connection_pool(dsn: str, connect_timeout_s: float) -> ConnectionPool:
    """One pool per DSN, shared by every repository instance in the process.

    A fresh connection per query cost a TLS handshake against the Supabase
    pooler (~3 s on the reference machine), which made every page load take
    5-7 s. The pool keeps connections open and returns each one after its
    transaction, so the handshake is paid once per process.
    """
    key = (dsn, int(connect_timeout_s))
    pool = _POOLS.get(key)
    if pool is not None:
        return pool
    with _POOLS_LOCK:
        pool = _POOLS.get(key)
        if pool is None:
            pool = ConnectionPool(
                conninfo=dsn,
                min_size=1,
                max_size=8,
                timeout=connect_timeout_s,
                kwargs={
                    "row_factory": dict_row,
                    "connect_timeout": int(connect_timeout_s),
                    # Supabase's transaction pooler does not keep prepared
                    # statements alive between transactions, so psycopg must
                    # not create them.
                    "prepare_threshold": None,
                },
            )
            _POOLS[key] = pool
    return pool


_SORT_COLUMNS: dict[SortField, str] = {
    "created_at": "created_at",
    "updated_at": "updated_at",
    "filename": "filename",
    "duration": "duration_s",
    "status": "status",
}

_COLUMNS = (
    "meeting_id",
    "recording_id",
    "filename",
    "sha256",
    "size_bytes",
    "status",
    "stage",
    "progress",
    "job_id",
    "attempts",
    "error",
    "title",
    "description",
    "duration_s",
    "language",
    "storage_backend",
    "audio_object_key",
    "warnings",
    "metrics",
    "created_at",
    "updated_at",
    "started_at",
    "completed_at",
    "schema_version",
)


def _row_to_record(row: dict[str, Any]) -> MeetingRecord:
    return MeetingRecord(
        meeting_id=str(row["meeting_id"]),
        recording_id=str(row["recording_id"]),
        filename=str(row["filename"]),
        sha256=str(row["sha256"]),
        size_bytes=int(row["size_bytes"]),
        status=MeetingStatus(str(row["status"])),
        stage=ProcessingStage(str(row["stage"])),
        progress=int(row["progress"]),
        job_id=row["job_id"],
        attempts=int(row["attempts"]),
        error=row["error"],
        title=row["title"],
        description=row["description"],
        duration_s=row["duration_s"],
        language=row["language"],
        storage_backend=str(row["storage_backend"]),
        audio_object_key=row["audio_object_key"],
        warnings=tuple(row["warnings"] or ()),
        metrics=dict(row["metrics"] or {}),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        schema_version=int(row["schema_version"]),
    )


class PostgresMeetingRepository:
    """Meeting state in a PostgreSQL table (one row per meeting)."""

    def __init__(
        self,
        *,
        database_url: str,
        table: str = "meetings",
        connect_timeout_s: float = 10.0,
    ) -> None:
        if not (database_url or "").strip():
            raise ValueError("database_url is required for the PostgreSQL repository")
        self._dsn = database_url.strip()
        self._table = validate_table_name(table)
        self._connect_timeout_s = connect_timeout_s

    @property
    def table(self) -> str:
        return self._table

    # -- connection --------------------------------------------------------

    @contextmanager
    def _connect(self) -> Iterator[psycopg.Connection[dict[str, Any]]]:
        pool = _connection_pool(self._dsn, self._connect_timeout_s)
        try:
            # The pool commits on a clean exit and rolls back on an exception,
            # then returns the connection for the next request.
            with pool.connection(timeout=self._connect_timeout_s) as connection:
                yield connection
        except PoolTimeout as exc:
            raise MeetingRepositoryError(
                f"could not connect to PostgreSQL: {exc}"
            ) from exc

    def ensure_schema(self) -> None:
        """Create the meeting table and indexes when they do not exist.

        The DDL comes from :mod:`app.repositories.schema`, the same definition
        ``scripts/init_supabase.py`` and its ``--print-sql`` output use.
        """
        try:
            with self._connect() as connection:
                for statement in meetings_table_statements(self._table):
                    connection.execute(statement)
        except psycopg.Error as exc:
            raise MeetingRepositoryError(
                f"could not create table {self._table!r}: {exc}"
            ) from exc

    # -- single record -----------------------------------------------------

    def save(self, record: MeetingRecord) -> None:
        placeholders = ", ".join(["%s"] * len(_COLUMNS))
        updates = ", ".join(
            f"{column} = EXCLUDED.{column}" for column in _COLUMNS if column != "meeting_id"
        )
        sql = (
            f"INSERT INTO {self._table} ({', '.join(_COLUMNS)}) "
            f"VALUES ({placeholders}) "
            f"ON CONFLICT (meeting_id) DO UPDATE SET {updates}"
        )
        values = (
            record.meeting_id,
            record.recording_id,
            record.filename,
            record.sha256,
            record.size_bytes,
            record.status.value,
            record.stage.value,
            record.progress,
            record.job_id,
            record.attempts,
            record.error,
            record.title,
            record.description,
            record.duration_s,
            record.language,
            record.storage_backend,
            record.audio_object_key,
            Jsonb(list(record.warnings)),
            Jsonb(record.metrics),
            record.created_at,
            record.updated_at,
            record.started_at,
            record.completed_at,
            record.schema_version,
        )
        try:
            with self._connect() as connection:
                connection.execute(sql, values)
        except psycopg.Error as exc:
            raise MeetingRepositoryError(
                f"could not write meeting {record.meeting_id!r}: {exc}"
            ) from exc

    def get(self, meeting_id: str) -> MeetingRecord | None:
        validate_meeting_id(meeting_id)
        try:
            with self._connect() as connection:
                row = connection.execute(
                    f"SELECT * FROM {self._table} WHERE meeting_id = %s",
                    (meeting_id,),
                ).fetchone()
        except psycopg.Error as exc:
            raise MeetingRepositoryError(
                f"could not read meeting {meeting_id!r}: {exc}"
            ) from exc
        return _row_to_record(row) if row else None

    def delete(self, meeting_id: str) -> bool:
        validate_meeting_id(meeting_id)
        try:
            with self._connect() as connection:
                result = connection.execute(
                    f"DELETE FROM {self._table} WHERE meeting_id = %s",
                    (meeting_id,),
                )
        except psycopg.Error as exc:
            raise MeetingRepositoryError(
                f"could not delete meeting {meeting_id!r}: {exc}"
            ) from exc
        return bool(result.rowcount)

    # -- queries -----------------------------------------------------------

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
        where: list[str] = []
        params: list[Any] = []

        if statuses:
            where.append("status = ANY(%s)")
            params.append([status.value for status in statuses])
        if search:
            needle = f"%{search.strip()}%"
            where.append(
                "(filename ILIKE %s OR coalesce(title, '') ILIKE %s OR meeting_id ILIKE %s)"
            )
            params.extend([needle, needle, needle])

        where_sql = f" WHERE {' AND '.join(where)}" if where else ""
        column = _SORT_COLUMNS.get(sort, "created_at")
        direction = "ASC" if order == "asc" else "DESC"

        try:
            with self._connect() as connection:
                rows = connection.execute(
                    f"SELECT * FROM {self._table}{where_sql} "
                    f"ORDER BY {column} {direction}, meeting_id {direction} "
                    f"LIMIT %s OFFSET %s",
                    (*params, limit, offset),
                ).fetchall()
                total_row = connection.execute(
                    f"SELECT count(*) AS total FROM {self._table}{where_sql}",
                    params,
                ).fetchone()
        except psycopg.Error as exc:
            raise MeetingRepositoryError(f"could not list meetings: {exc}") from exc

        total = int(total_row["total"]) if total_row else 0
        return [_row_to_record(row) for row in rows], total

    def find_active_by_sha256(self, sha256: str) -> MeetingRecord | None:
        if not sha256:
            return None
        try:
            with self._connect() as connection:
                row = connection.execute(
                    f"SELECT * FROM {self._table} "
                    "WHERE sha256 = %s "
                    "AND status = ANY(%s) "
                    "ORDER BY created_at DESC LIMIT 1",
                    (
                        sha256,
                        [
                            MeetingStatus.PENDING.value,
                            MeetingStatus.QUEUED.value,
                            MeetingStatus.PROCESSING.value,
                        ],
                    ),
                ).fetchone()
        except psycopg.Error as exc:
            raise MeetingRepositoryError(
                "could not look up an active meeting by content hash: "
                f"{exc}"
            ) from exc
        return _row_to_record(row) if row else None

    # -- transitions -------------------------------------------------------

    def claim(
        self,
        meeting_id: str,
        *,
        max_attempts: int,
        now: datetime | None = None,
    ) -> MeetingRecord | None:
        """Atomically move a queued (or retryable failed) meeting to processing."""
        validate_meeting_id(meeting_id)
        timestamp = now or datetime.now(UTC)
        try:
            with self._connect() as connection:
                row = connection.execute(
                    f"""
                    UPDATE {self._table}
                       SET status = 'processing',
                           stage = 'preprocessing',
                           progress = GREATEST(progress, 1),
                           attempts = attempts + 1,
                           error = NULL,
                           started_at = COALESCE(started_at, %s),
                           updated_at = %s
                     WHERE meeting_id = %s
                       AND status NOT IN ('completed', 'processing')
                       AND (status <> 'failed' OR attempts < %s)
                    RETURNING *
                    """,
                    (timestamp, timestamp, meeting_id, max_attempts),
                ).fetchone()
        except psycopg.Error as exc:
            raise MeetingRepositoryError(
                f"could not claim meeting {meeting_id!r}: {exc}"
            ) from exc
        return _row_to_record(row) if row else None
