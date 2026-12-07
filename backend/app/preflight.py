"""Deployment preflight for the external services the backend depends on.

:func:`run_preflight` is read-only: it connects, lists and pings, and never
creates, migrates or deletes anything. Every failure carries the exact variable
or setup step that is missing, so deployment problems surface before a meeting
upload fails midway.

Covered checks:

* PostgreSQL/Supabase database reachability and the shared table/index shape
  from :mod:`app.repositories.schema`.
* Supabase REST (service-role key) and the private storage bucket.
* Redis reachability, the queue backend setting and listening RQ workers.
* The Hugging Face token and access to the configured pyannote model.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
import psycopg
from psycopg import conninfo as pg_conninfo

from app.core.config import Settings
from app.repositories.schema import expected_columns, expected_indexes
from app.workers.queues import get_redis_connection

__all__ = ["Check", "PreflightReport", "run_preflight"]

CheckStatus = Literal["ok", "missing", "error", "disabled"]

_MARKERS: dict[str, str] = {
    "ok": "[ ok ]",
    "missing": "[MISS]",
    "error": "[FAIL]",
    "disabled": "[ -- ]",
}

_HF_API = "https://huggingface.co"
_INIT_HINT = "python scripts/init_supabase.py (run it from backend/; it is idempotent)"


@dataclass(frozen=True, slots=True)
class Check:
    """One service or resource that was verified."""

    name: str
    status: CheckStatus
    detail: str
    fix: str | None = None
    required: bool = True


@dataclass(frozen=True, slots=True)
class PreflightReport:
    """Every check, in the order it was run."""

    checks: tuple[Check, ...]

    @property
    def failures(self) -> tuple[Check, ...]:
        """Required checks that are missing or broken."""
        return tuple(
            check
            for check in self.checks
            if check.required and check.status in {"missing", "error"}
        )

    @property
    def ok(self) -> bool:
        return not self.failures

    @property
    def by_name(self) -> Mapping[str, Check]:
        return {check.name: check for check in self.checks}

    def render(self) -> str:
        width = max((len(check.name) for check in self.checks), default=0)
        lines = [
            f"{_MARKERS[check.status]}  {check.name:<{width}}  {check.detail}"
            for check in self.checks
        ]
        failures = self.failures
        lines.append("")
        if failures:
            lines.append(f"{len(failures)} required check(s) failed:")
            for check in failures:
                lines.append(f"  - {check.name}: {check.detail}")
                if check.fix:
                    lines.append(f"    fix: {check.fix}")
        else:
            lines.append("All required services are configured and reachable.")
        return "\n".join(lines)


# -- helpers ---------------------------------------------------------------


def _redact_dsn(dsn: str) -> str:
    """Describe a connection URL/DSN without its password."""
    try:
        parts = urlsplit(dsn)
    except ValueError:
        # A raw '[' or ']' in the password breaks urlsplit; libpq still parses it.
        parts = None
    if parts is not None and parts.scheme:
        user = f"{parts.username}@" if parts.username else ""
        host = parts.hostname or "?"
        port = f":{parts.port}" if parts.port else ""
        database = parts.path.lstrip("/") or "?"
        return f"{parts.scheme}://{user}{host}{port}/{database}"

    try:
        info = pg_conninfo.conninfo_to_dict(dsn)
    except Exception:
        return "<unparseable connection string>"
    user = str(info.get("user") or "")
    host = str(info.get("host") or "?")
    port = str(info.get("port") or "")
    database = str(info.get("dbname") or "?")
    return (
        f"postgresql://{user + '@' if user else ''}{host}{':' + port if port else ''}/{database}"
    )


def _dsn_problem(dsn: str) -> tuple[str, str] | None:
    """Explain the common Supabase connection-string mistakes on a failed connect."""
    try:
        info = pg_conninfo.conninfo_to_dict(dsn)
    except Exception:
        return (
            "SAMCI_DATABASE_URL is not a valid connection string",
            "Percent-encode special characters in the password (= @ : / [ ] % #) and keep "
            "the rest of the pooler string unchanged.",
        )

    host = str(info.get("host") or "")
    if host.startswith("db.") and host.endswith(".supabase.co"):
        return (
            f"SAMCI_DATABASE_URL uses {host}, the direct Supabase host (IPv6-only), "
            "which is not reachable from this machine",
            "Use the Session pooler string instead: Dashboard > Connect > Session pooler "
            "(postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com"
            ":5432/postgres?sslmode=require), percent-encoding special characters in the "
            "password.",
        )
    return None


def _service_headers(key: str) -> dict[str, str]:
    return {"apikey": key, "Authorization": f"Bearer {key}"}


def _short(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:300]


def _body(response: httpx.Response) -> str:
    text = " ".join(response.text.split())
    return text[:160]


# -- database --------------------------------------------------------------


def _check_database(settings: Settings) -> list[Check]:
    dsn = (settings.database_url or "").strip()
    if not dsn:
        return [
            Check(
                "database",
                "missing",
                "SAMCI_DATABASE_URL is not set, so meeting state is kept in local JSON files",
                fix=(
                    "Set SAMCI_DATABASE_URL to the Supabase pooler DSN "
                    "(Dashboard > Connect > Session pooler, with ?sslmode=require)."
                ),
            )
        ]

    try:
        with psycopg.connect(
            dsn, connect_timeout=8, prepare_threshold=None
        ) as connection:
            row = connection.execute("SHOW server_version").fetchone()
    except Exception as exc:  # connection refused, DNS, auth, TLS, ...
        problem = _dsn_problem(dsn)
        if problem is not None:
            detail, fix = problem
        else:
            detail = f"could not connect to {_redact_dsn(dsn)}: {_short(exc)}"
            fix = (
                "Check the host, port, database user and password in "
                "SAMCI_DATABASE_URL (Supabase pooler DSNs need ?sslmode=require)."
            )
        return [Check("database", "error", detail, fix=fix)]

    version = str(row[0]) if row else "unknown"
    checks = [
        Check("database", "ok", f"connected to {_redact_dsn(dsn)} (PostgreSQL {version})")
    ]
    checks.extend(_check_schema(settings))
    return checks


def _check_schema(settings: Settings) -> list[Check]:
    try:
        tables = expected_columns(
            meetings_table=settings.postgres_table, minutes_table=settings.mom_table
        )
        indexes = expected_indexes(
            meetings_table=settings.postgres_table, minutes_table=settings.mom_table
        )
    except ValueError as exc:
        return [
            Check(
                "database schema",
                "error",
                str(exc),
                fix="Fix SAMCI_POSTGRES_TABLE / SAMCI_MOM_TABLE to plain lowercase identifiers.",
            )
        ]

    checks: list[Check] = []
    try:
        with psycopg.connect(
            (settings.database_url or "").strip(),
            connect_timeout=8,
            prepare_threshold=None,
        ) as connection:
            for table, expected in tables.items():
                present_columns = {
                    row[0]
                    for row in connection.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = coalesce(current_schema(), 'public') "
                        "AND table_name = %s",
                        (table,),
                    )
                }
                if not present_columns:
                    checks.append(
                        Check(f"table {table}", "missing", "table does not exist", fix=_INIT_HINT)
                    )
                    continue

                present_indexes = {
                    row[0]
                    for row in connection.execute(
                        "SELECT indexname FROM pg_indexes "
                        "WHERE schemaname = coalesce(current_schema(), 'public') "
                        "AND tablename = %s",
                        (table,),
                    )
                }
                missing_columns = [name for name in expected if name not in present_columns]
                missing_indexes = [
                    name for name in indexes[table] if name not in present_indexes
                ]

                if missing_columns:
                    checks.append(
                        Check(
                            f"table {table}",
                            "error",
                            "exists but is missing column(s): "
                            + ", ".join(missing_columns[:6]),
                            fix=(
                                "CREATE TABLE IF NOT EXISTS will not add columns; apply the "
                                f"missing columns from `--print-sql` ({_INIT_HINT}) or drop the "
                                "empty table and re-run the init script."
                            ),
                        )
                    )
                elif missing_indexes:
                    checks.append(
                        Check(
                            f"table {table}",
                            "error",
                            "exists but is missing index(es): "
                            + ", ".join(missing_indexes),
                            fix=f"{_INIT_HINT} adds them with CREATE INDEX IF NOT EXISTS.",
                        )
                    )
                else:
                    checks.append(
                        Check(
                            f"table {table}",
                            "ok",
                            f"ready ({len(expected)} columns, "
                            f"{len(indexes[table])} indexes)",
                        )
                    )
    except psycopg.Error as exc:
        return [
            Check(
                "database schema",
                "error",
                f"could not inspect the schema: {_short(exc)}",
                fix="Re-run once the database connection above succeeds.",
            )
        ]
    return checks


# -- supabase --------------------------------------------------------------


def _check_supabase(settings: Settings, http: httpx.Client) -> list[Check]:
    url = (settings.supabase_url or "").strip().rstrip("/")
    key = (settings.supabase_service_role_key or "").strip()

    if not url and not key:
        return [
            Check(
                "supabase API",
                "missing",
                "SAMCI_SUPABASE_URL and SAMCI_SUPABASE_SERVICE_ROLE_KEY are not set, "
                "so audio and minutes stay local",
                fix=(
                    "Copy the project URL and the service_role key from "
                    "Dashboard > Project Settings > API into backend/.env."
                ),
            )
        ]
    if not url:
        return [
            Check(
                "supabase API",
                "missing",
                "SAMCI_SUPABASE_URL is not set",
                fix="Set it to https://<project-ref>.supabase.co (no trailing path).",
            )
        ]
    if not key:
        return [
            Check(
                "supabase API",
                "missing",
                "SAMCI_SUPABASE_SERVICE_ROLE_KEY is not set",
                fix="Set it to the service_role key from Dashboard > Project Settings > API.",
            )
        ]

    headers = _service_headers(key)
    try:
        response = http.get(f"{url}/rest/v1/", headers=headers)
    except httpx.HTTPError as exc:
        return [
            Check(
                "supabase API",
                "error",
                f"could not reach {url}: {_short(exc)}",
                fix="Check SAMCI_SUPABASE_URL and this machine's network/proxy settings.",
            )
        ]

    if response.status_code in (401, 403):
        return [
            Check(
                "supabase API",
                "error",
                f"{url} rejected the service role key (HTTP {response.status_code})",
                fix=(
                    "Re-copy SAMCI_SUPABASE_SERVICE_ROLE_KEY from "
                    "Dashboard > Project Settings > API (service_role, not anon)."
                ),
            )
        ]
    if response.status_code >= 400:
        return [
            Check(
                "supabase API",
                "error",
                f"{url}/rest/v1/ returned HTTP {response.status_code}: {_body(response)}",
                fix="Verify the project URL and that the project is not paused.",
            )
        ]

    return [
        Check("supabase API", "ok", f"{url} (PostgREST reachable, key accepted)"),
        _check_bucket(settings, http, url, headers),
        _check_rest_table(settings, http, url, headers),
    ]


def _check_bucket(
    settings: Settings, http: httpx.Client, url: str, headers: dict[str, str]
) -> Check:
    bucket = settings.supabase_storage_bucket
    try:
        response = http.get(f"{url}/storage/v1/bucket/{bucket}", headers=headers)
    except httpx.HTTPError as exc:
        return Check(
            "storage bucket",
            "error",
            f"could not list buckets: {_short(exc)}",
            fix="Check the network connection to Supabase Storage.",
        )

    if response.status_code == 200:
        try:
            is_public = bool(response.json().get("public"))
        except ValueError:
            is_public = False
        if is_public:
            return Check(
                "storage bucket",
                "error",
                f"bucket {bucket!r} is public; meeting audio must not be publicly readable",
                fix=(
                    f"Set the bucket to private (Dashboard > Storage > {bucket} > "
                    "Settings), or DELETE and re-create it with "
                    "`python scripts/init_supabase.py --storage-only`."
                ),
            )
        return Check("storage bucket", "ok", f"private bucket {bucket!r} exists")

    if response.status_code == 404 or (
        response.status_code == 400 and "not found" in response.text.lower()
    ):
        return Check(
            "storage bucket",
            "missing",
            f"bucket {bucket!r} does not exist",
            fix="python scripts/init_supabase.py --storage-only",
        )
    if response.status_code in (401, 403):
        return Check(
            "storage bucket",
            "error",
            f"service role key rejected by Storage (HTTP {response.status_code})",
            fix="Use the service_role key, not the anon key.",
        )
    return Check(
        "storage bucket",
        "error",
        f"Storage returned HTTP {response.status_code}: {_body(response)}",
        fix="Check that Storage is enabled for the project.",
    )


def _check_rest_table(
    settings: Settings, http: httpx.Client, url: str, headers: dict[str, str]
) -> Check:
    table = settings.mom_table
    try:
        response = http.get(
            f"{url}/rest/v1/{table}",
            params={"select": "meeting_id", "limit": "1"},
            headers=headers,
        )
    except httpx.HTTPError as exc:
        return Check(
            "minutes REST table",
            "error",
            f"could not query {table!r}: {_short(exc)}",
            fix="Check the network connection to Supabase.",
        )

    if response.status_code == 200:
        return Check(
            "minutes REST table", "ok", f"table {table!r} readable through PostgREST"
        )
    if response.status_code == 404:
        return Check(
            "minutes REST table",
            "missing",
            f"table {table!r} does not exist or is not exposed by PostgREST",
            fix="python scripts/init_supabase.py --database-only",
        )
    if response.status_code in (401, 403):
        return Check(
            "minutes REST table",
            "error",
            f"the key may not read {table!r} (HTTP {response.status_code})",
            fix="Use the service_role key; RLS with the anon key hides the table.",
        )
    return Check(
        "minutes REST table",
        "error",
        f"PostgREST returned HTTP {response.status_code}: {_body(response)}",
        fix="Apply the table DDL with `python scripts/init_supabase.py --print-sql`.",
    )


# -- redis / workers -------------------------------------------------------


def _check_redis(settings: Settings, connection: Any | None) -> list[Check]:
    if settings.queue_backend != "redis":
        return [
            Check(
                "redis",
                "disabled",
                f"queue backend is {settings.queue_backend!r}: jobs run in-process, "
                "no worker is used",
                fix=(
                    "Set SAMCI_QUEUE_BACKEND=redis and point SAMCI_REDIS_URL at your Redis "
                    "instance to run the background workers."
                ),
                required=False,
            )
        ]

    try:
        client = connection or get_redis_connection(settings)
        client.ping()
    except Exception as exc:
        return [
            Check(
                "redis",
                "error",
                f"ping {_redact_dsn(settings.redis_url)} failed: {_short(exc)}",
                fix=(
                    "Start Redis or point SAMCI_REDIS_URL at the hosted instance "
                    "(use rediss:// when TLS is required)."
                ),
            )
        ]

    version = ""
    try:
        version = str(client.info("server").get("redis_version") or "")
    except Exception:  # INFO can be disabled on managed instances
        version = ""

    checks = [
        Check(
            "redis",
            "ok",
            f"ping ok ({_redact_dsn(settings.redis_url)}"
            + (f", Redis {version})" if version else ")"),
        )
    ]
    checks.append(_check_workers(client))
    return checks


def _check_workers(connection: Any) -> Check:
    from rq import Worker

    try:
        workers = Worker.all(connection=connection)
    except Exception as exc:
        return Check(
            "workers",
            "error",
            f"could not list RQ workers: {_short(exc)}",
            fix="Start a worker with: python -m app.workers.worker",
        )

    names = [str(getattr(worker, "name", "?")) for worker in workers]
    if not names:
        return Check(
            "workers",
            "missing",
            "no RQ worker is listening, so queued meetings never start",
            fix="In backend/: python -m app.workers.worker (keep it running next to the API)",
            required=False,
        )
    return Check("workers", "ok", f"{len(names)} listening: {', '.join(names[:4])}")


# -- hugging face ----------------------------------------------------------


def _check_hugging_face(settings: Settings, http: httpx.Client) -> Check:
    token = (settings.hf_token or "").strip()
    model = settings.pyannote_model
    required = settings.diarization_backend == "pyannote"
    model_url = f"{_HF_API}/{model}"

    if not token:
        if required:
            return Check(
                "hugging face token",
                "missing",
                "SAMCI_DIARIZATION_BACKEND=pyannote but SAMCI_HF_TOKEN is empty",
                fix=(
                    f"Accept the terms at {model_url} and set SAMCI_HF_TOKEN to a read "
                    "token from https://huggingface.co/settings/tokens."
                ),
            )
        return Check(
            "hugging face token",
            "disabled",
            "diarization is off (SAMCI_DIARIZATION_BACKEND=none)",
            fix=(
                "Set SAMCI_DIARIZATION_BACKEND=pyannote and SAMCI_HF_TOKEN to enable "
                "speaker attribution."
            ),
            required=False,
        )

    headers = {"Authorization": f"Bearer {token}"}
    try:
        response = http.get(f"{_HF_API}/api/whoami-v2", headers=headers)
    except httpx.HTTPError as exc:
        return Check(
            "hugging face token",
            "error",
            f"could not reach huggingface.co: {_short(exc)}",
            fix="Check this machine's network/proxy settings and retry.",
            required=required,
        )

    if response.status_code in (401, 403):
        return Check(
            "hugging face token",
            "error",
            "Hugging Face rejected the token (HTTP 401)",
            fix="Create a new read token at https://huggingface.co/settings/tokens.",
            required=required,
        )
    if response.status_code >= 400:
        return Check(
            "hugging face token",
            "error",
            f"whoami returned HTTP {response.status_code}: {_body(response)}",
            fix="Retry; if it persists, replace SAMCI_HF_TOKEN.",
            required=required,
        )

    try:
        account = str(response.json().get("name") or "unknown")
    except ValueError:
        account = "unknown"

    try:
        probe = http.get(
            f"{model_url}/resolve/main/config.yaml",
            headers=headers,
            follow_redirects=True,
        )
    except httpx.HTTPError as exc:
        return Check(
            "hugging face token",
            "error",
            f"token is valid ({account}) but {model} could not be checked: {_short(exc)}",
            fix=f"Check access to {model_url} in a browser.",
            required=required,
        )

    if probe.status_code in (401, 403):
        return Check(
            "hugging face token",
            "error",
            f"token is valid ({account}) but {model} is gated for this account",
            fix=(
                f"Accept the model terms at {model_url} with the same account, then retry."
            ),
            required=required,
        )
    if probe.status_code == 404:
        return Check(
            "hugging face token",
            "error",
            f"{model} was not found (HTTP 404)",
            fix="Check SAMCI_PYANNOTE_MODEL (typo?) or accept access to the model.",
            required=required,
        )
    if probe.status_code >= 400:
        return Check(
            "hugging face token",
            "error",
            f"{model} returned HTTP {probe.status_code}",
            fix=f"Check access to {model_url} in a browser.",
            required=required,
        )

    return Check(
        "hugging face token",
        "ok",
        f"token valid ({account}) and {model} accessible",
        required=required,
    )


# -- entry point -----------------------------------------------------------


def run_preflight(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
    redis_connection: Any | None = None,
) -> PreflightReport:
    """Run every check without changing any state."""
    owns_client = http_client is None
    http = http_client or httpx.Client(timeout=15.0, follow_redirects=True)
    try:
        checks = [
            *_check_database(settings),
            *_check_supabase(settings, http),
            *_check_redis(settings, redis_connection),
            _check_hugging_face(settings, http),
        ]
    finally:
        if owns_client:
            http.close()
    return PreflightReport(tuple(checks))
