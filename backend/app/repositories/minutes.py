"""Persistence of generated Minutes of Meeting.

Two adapters behind one protocol:

* :class:`SupabaseMinutesRepository` upserts the document through the Supabase
  REST API (``POST /rest/v1/<table>?on_conflict=meeting_id``) using the service
  role key. The key is read from settings and only ever sent as a request
  header; it is never logged or stored in the row.
* :class:`LocalMinutesRepository` keeps the same document on disk for
  development and tests, where no Supabase credentials exist.

The Supabase table is defined once in :mod:`app.repositories.schema`
(``minutes_table_statements``); ``scripts/init_supabase.py`` creates it and
``--print-sql`` prints the same DDL. One row per meeting:

    meeting_id     text primary key
    generated_at   timestamptz not null
    schema_version integer not null
    payload        jsonb not null

Only ``httpx`` is used, so the module adds no dependency to the service.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx
import structlog

from app.core.config import Settings
from app.storage.originals import validate_recording_id

_log = structlog.get_logger("app.repositories.minutes")

MOM_FILENAME = "minutes_of_meeting.json"

# One keep-alive client per Supabase endpoint, shared by every repository
# instance in the process. A client per repository meant every meeting page
# paid a fresh TLS handshake (~1 s) to PostgREST; ``httpx.Client`` is thread
# safe, so the process can reuse its connection pool.
_CLIENTS: dict[tuple[str, float], httpx.Client] = {}
_CLIENTS_LOCK = threading.Lock()


def _shared_client(base: str, timeout_s: float) -> httpx.Client:
    key = (base, timeout_s)
    with _CLIENTS_LOCK:
        client = _CLIENTS.get(key)
        if client is None or client.is_closed:
            client = httpx.Client(timeout=timeout_s)
            _CLIENTS[key] = client
        return client


class MinutesPersistenceError(Exception):
    """The document could not be stored."""


@dataclass(frozen=True, slots=True)
class SavedMinutes:
    """Where the document ended up, for the caller to report."""

    meeting_id: str
    backend: str
    location: str

    def to_dict(self) -> dict[str, str]:
        return {
            "meeting_id": self.meeting_id,
            "backend": self.backend,
            "location": self.location,
        }


class MinutesRepository(Protocol):
    def save(self, meeting_id: str, payload: Mapping[str, Any]) -> SavedMinutes: ...

    def get(self, meeting_id: str) -> dict[str, Any] | None: ...

    def delete(self, meeting_id: str) -> bool: ...


class LocalMinutesRepository:
    """Atomic JSON persistence under ``<recordings>/<meeting_id>``."""

    def __init__(self, recordings_root: Path | str) -> None:
        self._root = Path(recordings_root)

    @property
    def root(self) -> Path:
        return self._root

    def path_for(self, meeting_id: str) -> Path:
        return self._root / validate_recording_id(meeting_id) / MOM_FILENAME

    def save(self, meeting_id: str, payload: Mapping[str, Any]) -> SavedMinutes:
        destination = self.path_for(meeting_id)
        destination.parent.mkdir(parents=True, exist_ok=True)

        partial = destination.with_name(f"{destination.name}.part")
        try:
            partial.write_text(
                json.dumps(dict(payload), indent=2, ensure_ascii=False, allow_nan=False),
                encoding="utf-8",
            )
            os.replace(partial, destination)
        except OSError as exc:
            raise MinutesPersistenceError(
                f"could not write minutes of meeting for {meeting_id!r}: {exc}"
            ) from exc

        _log.info("mom.persisted", meeting_id=meeting_id, path=str(destination))
        return SavedMinutes(meeting_id=meeting_id, backend="local", location=str(destination))

    def get(self, meeting_id: str) -> dict[str, Any] | None:
        path = self.path_for(meeting_id)
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def delete(self, meeting_id: str) -> bool:
        path = self.path_for(meeting_id)
        if not path.is_file():
            return False
        try:
            path.unlink()
        except OSError as exc:
            raise MinutesPersistenceError(
                f"could not delete minutes for {meeting_id!r}: {exc}"
            ) from exc
        _log.info("mom.deleted", meeting_id=meeting_id, path=str(path))
        return True


class SupabaseMinutesRepository:
    """Upsert one ``meeting_minutes`` row per meeting through the REST API."""

    def __init__(
        self,
        *,
        supabase_url: str,
        service_role_key: str,
        table: str = "meeting_minutes",
        timeout_s: float = 10.0,
        client: httpx.Client | None = None,
    ) -> None:
        base = supabase_url.strip().rstrip("/")
        if not base:
            raise MinutesPersistenceError("Supabase URL is empty")
        if not service_role_key.strip():
            raise MinutesPersistenceError("Supabase service role key is empty")

        self._table = table
        self._endpoint = f"{base}/rest/v1/{table}"
        self._client = client or _shared_client(base, timeout_s)
        # The key stays in memory only; httpx does not log headers by default.
        self._headers = {
            "apikey": service_role_key,
            "Authorization": f"Bearer {service_role_key}",
            "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates,return=minimal",
        }

    @property
    def endpoint(self) -> str:
        return self._endpoint

    def save(self, meeting_id: str, payload: Mapping[str, Any]) -> SavedMinutes:
        validate_recording_id(meeting_id)
        row = {
            "meeting_id": meeting_id,
            "generated_at": payload.get("generated_at"),
            "schema_version": payload.get("schema_version"),
            "payload": dict(payload),
        }
        try:
            response = self._client.post(
                self._endpoint,
                params={"on_conflict": "meeting_id"},
                headers=self._headers,
                json=row,
            )
        except httpx.HTTPError as exc:
            raise MinutesPersistenceError(
                f"Supabase request failed for meeting {meeting_id!r}: {exc}"
            ) from exc

        if response.status_code >= 400:
            raise MinutesPersistenceError(
                f"Supabase rejected minutes for meeting {meeting_id!r} "
                f"with HTTP {response.status_code}: {response.text[:200]}"
            )

        _log.info("mom.persisted", meeting_id=meeting_id, table=self._table)
        return SavedMinutes(meeting_id=meeting_id, backend="supabase", location=self._endpoint)

    def get(self, meeting_id: str) -> dict[str, Any] | None:
        validate_recording_id(meeting_id)
        try:
            response = self._client.get(
                self._endpoint,
                params={
                    "meeting_id": f"eq.{meeting_id}",
                    "select": "payload",
                    "limit": "1",
                },
                headers=self._headers,
            )
        except httpx.HTTPError as exc:
            raise MinutesPersistenceError(
                f"Supabase request failed for meeting {meeting_id!r}: {exc}"
            ) from exc

        if response.status_code >= 400:
            raise MinutesPersistenceError(
                f"Supabase returned HTTP {response.status_code} for meeting {meeting_id!r}"
            )
        rows = response.json()
        if not rows:
            return None
        return rows[0].get("payload")

    def delete(self, meeting_id: str) -> bool:
        validate_recording_id(meeting_id)
        try:
            response = self._client.delete(
                self._endpoint,
                params={"meeting_id": f"eq.{meeting_id}"},
                headers={**self._headers, "Prefer": "return=minimal"},
            )
        except httpx.HTTPError as exc:
            raise MinutesPersistenceError(
                f"Supabase request failed for meeting {meeting_id!r}: {exc}"
            ) from exc

        if response.status_code >= 400:
            raise MinutesPersistenceError(
                f"Supabase returned HTTP {response.status_code} deleting minutes "
                f"for meeting {meeting_id!r}"
            )
        _log.info("mom.deleted", meeting_id=meeting_id, table=self._table)
        return True


def resolve_minutes_repository(
    settings: Settings, *, recordings_root: Path | str | None = None
) -> MinutesRepository:
    """Pick Supabase when credentials are configured, else the local store.

    A half-configured Supabase (URL without key, or a key without URL) is an
    error rather than a silent fallback, because that would hide a deployment
    mistake and write minutes to a container filesystem.
    """
    has_url = bool((settings.supabase_url or "").strip())
    has_key = bool((settings.supabase_service_role_key or "").strip())

    if has_url and has_key:
        return SupabaseMinutesRepository(
            supabase_url=settings.supabase_url or "",
            service_role_key=settings.supabase_service_role_key or "",
            table=settings.mom_table,
            timeout_s=settings.mom_request_timeout_s,
        )
    if has_url != has_key:
        missing = "SAMCI_SUPABASE_SERVICE_ROLE_KEY" if has_url else "SAMCI_SUPABASE_URL"
        raise MinutesPersistenceError(
            f"Supabase is partially configured; set {missing} or unset both values."
        )
    return LocalMinutesRepository(recordings_root or settings.recordings_dir)
