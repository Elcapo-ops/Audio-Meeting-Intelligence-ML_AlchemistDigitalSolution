"""The schema DDL is defined once and shared by every caller.

These tests fail if the repository, ``scripts/init_supabase.py`` and
``--print-sql`` ever drift apart: all three must build from
:mod:`app.repositories.schema`.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import psycopg
import pytest
from app.core.config import Settings
from app.repositories.postgres_meetings import PostgresMeetingRepository
from app.repositories.schema import (
    expected_columns,
    expected_indexes,
    meetings_table_statements,
    minutes_table_statements,
    render_sql,
    schema_statements,
    validate_table_name,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
DSN = (os.environ.get("SAMCI_TEST_DATABASE_URL") or "").strip()

QA_MEETINGS = "qa_schema_meetings"
QA_MINUTES = "qa_schema_minutes"


def _load_init_script():
    spec = importlib.util.spec_from_file_location(
        "samci_init_supabase", BACKEND_DIR / "scripts" / "init_supabase.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_meetings_ddl_contains_the_table_and_every_index() -> None:
    sql = render_sql(meetings_table_statements(QA_MEETINGS))

    assert f"CREATE TABLE IF NOT EXISTS {QA_MEETINGS}" in sql
    for index in expected_indexes(meetings_table=QA_MEETINGS, minutes_table=QA_MINUTES)[QA_MEETINGS]:
        assert f"CREATE INDEX IF NOT EXISTS {index}" in sql


def test_minutes_ddl_contains_the_generated_at_index() -> None:
    sql = render_sql(minutes_table_statements(QA_MINUTES))

    assert f"CREATE TABLE IF NOT EXISTS {QA_MINUTES}" in sql
    assert f"CREATE INDEX IF NOT EXISTS {QA_MINUTES}_generated_at_idx" in sql


def test_render_sql_is_a_paste_ready_script() -> None:
    lines = render_sql(schema_statements(meetings_table=QA_MEETINGS, minutes_table=QA_MINUTES))

    assert lines.count("CREATE TABLE") == 2
    assert lines.count("CREATE INDEX") == 4
    assert lines.rstrip().endswith(";")
    assert "{{" not in lines


def test_print_sql_uses_the_shared_definition(capsys: pytest.CaptureFixture[str]) -> None:
    init_script = _load_init_script()
    settings = Settings(_env_file=None, postgres_table=QA_MEETINGS, mom_table=QA_MINUTES)

    init_script.print_sql(settings)
    printed = capsys.readouterr().out

    assert printed.strip() == render_sql(
        schema_statements(meetings_table=QA_MEETINGS, minutes_table=QA_MINUTES)
    )


def test_table_names_must_be_plain_identifiers() -> None:
    assert validate_table_name("meeting_minutes") == "meeting_minutes"
    for bad in ("Meetings", "meetings;drop table x", "", "1_meetings", "a" * 64):
        with pytest.raises(ValueError, match="table name"):
            validate_table_name(bad)


@pytest.mark.skipif(not DSN, reason="SAMCI_TEST_DATABASE_URL is not set")
def test_ddl_and_print_sql_create_the_same_tables_and_indexes() -> None:
    tables = expected_columns(meetings_table=QA_MEETINGS, minutes_table=QA_MINUTES)
    indexes = expected_indexes(meetings_table=QA_MEETINGS, minutes_table=QA_MINUTES)
    printed = render_sql(schema_statements(meetings_table=QA_MEETINGS, minutes_table=QA_MINUTES))

    try:
        with psycopg.connect(DSN) as connection:
            # Execute the exact text --print-sql prints, twice: it must be
            # paste-ready and idempotent.
            for _ in range(2):
                for statement in printed.split(";"):
                    if statement.strip():
                        connection.execute(statement)

            # The runtime repository (ensure_schema) targets the same shape.
            PostgresMeetingRepository(database_url=DSN, table=QA_MEETINGS).ensure_schema()

            for table, expected in tables.items():
                columns = {
                    row[0]
                    for row in connection.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = coalesce(current_schema(), 'public') "
                        "AND table_name = %s",
                        (table,),
                    )
                }
                assert columns == set(expected)

                present = {
                    row[0]
                    for row in connection.execute(
                        "SELECT indexname FROM pg_indexes "
                        "WHERE schemaname = coalesce(current_schema(), 'public') "
                        "AND tablename = %s",
                        (table,),
                    )
                }
                assert set(indexes[table]) <= present
    finally:
        with psycopg.connect(DSN) as connection:
            connection.execute(f"DROP TABLE IF EXISTS {QA_MEETINGS}, {QA_MINUTES}")
