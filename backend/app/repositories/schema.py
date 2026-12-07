"""Single definition of the PostgreSQL schema.

The runtime repository (:meth:`PostgresMeetingRepository.ensure_schema`), the
setup script (``scripts/init_supabase.py``) and its ``--print-sql`` output all
build their DDL from this module, so a database created by the application
cannot drift from the one created in the Supabase SQL editor.

Every statement is idempotent (``IF NOT EXISTS``) and takes the table name, so
tests and a differently-named deployment use the same definition.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

__all__ = [
    "MEETING_TABLE",
    "MINUTES_TABLE",
    "expected_columns",
    "expected_indexes",
    "meetings_table_statements",
    "minutes_table_statements",
    "render_sql",
    "schema_statements",
    "validate_table_name",
]

MEETING_TABLE = "meetings"
MINUTES_TABLE = "meeting_minutes"

# A table name is interpolated into DDL, so it may only be a plain unquoted
# identifier (63 bytes is PostgreSQL's identifier limit).
_TABLE_PATTERN = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")

_MEETING_COLUMNS: tuple[tuple[str, str], ...] = (
    ("meeting_id", "text PRIMARY KEY"),
    ("recording_id", "text NOT NULL"),
    ("filename", "text NOT NULL"),
    ("sha256", "text NOT NULL"),
    ("size_bytes", "bigint NOT NULL"),
    ("status", "text NOT NULL"),
    ("stage", "text NOT NULL"),
    ("progress", "integer NOT NULL DEFAULT 0"),
    ("job_id", "text"),
    ("attempts", "integer NOT NULL DEFAULT 0"),
    ("error", "text"),
    ("title", "text"),
    ("description", "text"),
    ("duration_s", "double precision"),
    ("language", "text"),
    ("storage_backend", "text NOT NULL DEFAULT 'local'"),
    ("audio_object_key", "text"),
    ("warnings", "jsonb NOT NULL DEFAULT '[]'::jsonb"),
    ("metrics", "jsonb NOT NULL DEFAULT '{}'::jsonb"),
    ("created_at", "timestamptz NOT NULL"),
    ("updated_at", "timestamptz NOT NULL"),
    ("started_at", "timestamptz"),
    ("completed_at", "timestamptz"),
    ("schema_version", "integer NOT NULL DEFAULT 1"),
)

_MINUTES_COLUMNS: tuple[tuple[str, str], ...] = (
    ("meeting_id", "text PRIMARY KEY"),
    ("generated_at", "timestamptz NOT NULL"),
    ("schema_version", "integer NOT NULL"),
    ("payload", "jsonb NOT NULL"),
)

# (name suffix after the table, indexed expression). Timestamps are DESC because
# the list view is newest-first.
_MEETING_INDEXES: tuple[tuple[str, str], ...] = (
    ("_sha256_idx", "sha256"),
    ("_status_idx", "status"),
    ("_created_at_idx", "created_at DESC"),
)
_MINUTES_INDEXES: tuple[tuple[str, str], ...] = (("_generated_at_idx", "generated_at DESC"),)


def validate_table_name(table: str) -> str:
    """Return ``table`` when it is a safe unquoted SQL identifier."""
    name = (table or "").strip()
    if not _TABLE_PATTERN.match(name):
        raise ValueError(
            f"table name {table!r} must start with a lowercase letter or underscore "
            "and contain only lowercase letters, digits and underscores (max 63)"
        )
    return name


def _table_statements(
    table: str,
    columns: tuple[tuple[str, str], ...],
    indexes: tuple[tuple[str, str], ...],
) -> tuple[str, ...]:
    name = validate_table_name(table)
    body = ",\n    ".join(f"{column:<17} {definition}" for column, definition in columns)
    statements = [f"CREATE TABLE IF NOT EXISTS {name} (\n    {body}\n)"]
    statements.extend(
        f"CREATE INDEX IF NOT EXISTS {name}{suffix} ON {name} ({expression})"
        for suffix, expression in indexes
    )
    return tuple(statements)


def meetings_table_statements(table: str = MEETING_TABLE) -> tuple[str, ...]:
    """DDL for the meeting-state table and its lookup indexes."""
    return _table_statements(table, _MEETING_COLUMNS, _MEETING_INDEXES)


def minutes_table_statements(table: str = MINUTES_TABLE) -> tuple[str, ...]:
    """DDL for the minutes-of-meeting document table and its index."""
    return _table_statements(table, _MINUTES_COLUMNS, _MINUTES_INDEXES)


def schema_statements(
    *, meetings_table: str = MEETING_TABLE, minutes_table: str = MINUTES_TABLE
) -> tuple[str, ...]:
    """Every statement needed by a deployment, in dependency-free order."""
    return (*meetings_table_statements(meetings_table), *minutes_table_statements(minutes_table))


def expected_columns(
    *, meetings_table: str = MEETING_TABLE, minutes_table: str = MINUTES_TABLE
) -> dict[str, tuple[str, ...]]:
    """Table -> column names, used to detect a stale table shape."""
    return {
        validate_table_name(meetings_table): tuple(name for name, _ in _MEETING_COLUMNS),
        validate_table_name(minutes_table): tuple(name for name, _ in _MINUTES_COLUMNS),
    }


def expected_indexes(
    *, meetings_table: str = MEETING_TABLE, minutes_table: str = MINUTES_TABLE
) -> dict[str, tuple[str, ...]]:
    """Table -> index names created by :func:`schema_statements`."""
    meetings = validate_table_name(meetings_table)
    minutes = validate_table_name(minutes_table)
    return {
        meetings: tuple(f"{meetings}{suffix}" for suffix, _ in _MEETING_INDEXES),
        minutes: tuple(f"{minutes}{suffix}" for suffix, _ in _MINUTES_INDEXES),
    }


def render_sql(statements: Iterable[str]) -> str:
    """Render statements as a paste-ready script for the Supabase SQL editor."""
    rendered: list[str] = []
    for statement in statements:
        sql = statement.strip()
        if not sql.endswith(";"):
            sql = f"{sql};"
        rendered.append(sql)
    return "\n\n".join(rendered)
