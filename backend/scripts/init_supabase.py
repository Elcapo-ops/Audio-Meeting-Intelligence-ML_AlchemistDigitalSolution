"""Create the Supabase/PostgreSQL schema and the Storage bucket.

Run from ``backend/`` after putting real values in ``backend/.env`` (or the
process environment)::

    python scripts/init_supabase.py
    python scripts/init_supabase.py --database-only
    python scripts/init_supabase.py --storage-only
    python scripts/init_supabase.py --print-sql

It reads:

* ``SAMCI_DATABASE_URL`` - Supabase pooler / PostgreSQL DSN (creates the
  ``meetings`` and ``meeting_minutes`` tables plus indexes).
* ``SAMCI_SUPABASE_URL`` and ``SAMCI_SUPABASE_SERVICE_ROLE_KEY`` - creates the
  private storage bucket ``SAMCI_SUPABASE_STORAGE_BUCKET``.

The DDL lives in :mod:`app.repositories.schema` and is shared with the runtime
repository and with ``--print-sql``, so a database created here cannot drift
from the one the application expects.

Every step is idempotent, so the script is safe to run repeatedly and on every
deploy. Secrets are never printed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Make ``app`` importable when the script is run as ``python scripts/...``.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psycopg  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.repositories.postgres_meetings import PostgresMeetingRepository  # noqa: E402
from app.repositories.schema import (  # noqa: E402
    minutes_table_statements,
    render_sql,
    schema_statements,
    validate_table_name,
)
from app.storage.supabase_admin import (  # noqa: E402
    SupabaseAdminError,
    ensure_bucket,
)


def init_database(settings: Settings) -> list[str]:
    """Create the meetings and minutes tables. Returns the table names."""
    dsn = (settings.database_url or "").strip()
    if not dsn:
        raise SystemExit(
            "SAMCI_DATABASE_URL is not set. Add the Supabase pooler connection "
            "string to backend/.env first."
        )

    try:
        meetings_table = validate_table_name(settings.postgres_table)
        minutes_table = validate_table_name(settings.mom_table)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    repository = PostgresMeetingRepository(database_url=dsn, table=meetings_table)
    repository.ensure_schema()

    try:
        with psycopg.connect(dsn, prepare_threshold=None) as connection:
            for statement in minutes_table_statements(minutes_table):
                connection.execute(statement)
    except psycopg.Error as exc:
        raise SystemExit(f"could not create the minutes table: {exc}") from exc

    return [meetings_table, minutes_table]


def init_storage(settings: Settings) -> str:
    """Create the private storage bucket. Returns ``created`` or ``exists``."""
    url = (settings.supabase_url or "").strip()
    key = (settings.supabase_service_role_key or "").strip()
    if not url or not key:
        raise SystemExit(
            "SAMCI_SUPABASE_URL and SAMCI_SUPABASE_SERVICE_ROLE_KEY are required "
            "to create the storage bucket. Add them to backend/.env first."
        )
    try:
        return ensure_bucket(
            supabase_url=url,
            service_role_key=key,
            bucket=settings.supabase_storage_bucket,
            timeout_s=settings.supabase_storage_timeout_s,
        )
    except SupabaseAdminError as exc:
        raise SystemExit(f"storage setup failed: {exc}") from exc


def print_sql(settings: Settings) -> None:
    """Print the DDL so it can be pasted into the Supabase SQL editor."""
    try:
        statements = schema_statements(
            meetings_table=settings.postgres_table, minutes_table=settings.mom_table
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    print(render_sql(statements))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-only", action="store_true")
    parser.add_argument("--storage-only", action="store_true")
    parser.add_argument("--print-sql", action="store_true")
    args = parser.parse_args(argv)

    settings = Settings()

    if args.print_sql:
        print_sql(settings)
        return 0

    if not args.storage_only:
        tables = init_database(settings)
        print(f"database: ready (tables: {', '.join(tables)})")

    if not args.database_only:
        result = init_storage(settings)
        print(f"storage: bucket {settings.supabase_storage_bucket!r} {result}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
