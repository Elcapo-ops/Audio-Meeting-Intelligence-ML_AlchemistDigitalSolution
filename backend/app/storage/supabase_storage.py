"""Supabase Storage adapter for meeting audio.

The Worker needs the original and processed audio on the local filesystem while
it runs, so the upload service always keeps a local copy and mirrors it to the
bucket when Supabase credentials are configured. Deletion removes the remote
object too, so "delete meeting" really deletes the audio.

Only ``httpx`` is used. The service-role key is sent as a header and is never
logged, stored in the meeting record or returned by the API.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Protocol

import httpx
import structlog

from app.core.config import Settings
from app.core.errors import ConfigurationError
from app.storage.originals import validate_recording_id

_log = structlog.get_logger("app.storage.supabase")


class AudioStorageError(Exception):
    """Uploading or deleting audio in object storage failed."""


class AudioStorage(Protocol):
    def upload(self, local_path: Path, object_key: str) -> str: ...

    def delete(self, object_key: str) -> bool: ...


class SupabaseAudioStorage:
    """Minimal Supabase Storage client (upload/delete one object at a time)."""

    def __init__(
        self,
        *,
        supabase_url: str,
        service_role_key: str,
        bucket: str = "meeting-audio",
        timeout_s: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        base = supabase_url.strip().rstrip("/")
        if not base:
            raise AudioStorageError("Supabase URL is empty")
        if not service_role_key.strip():
            raise AudioStorageError("Supabase service role key is empty")
        if not bucket.strip():
            raise AudioStorageError("Supabase storage bucket is empty")

        self._bucket = bucket.strip()
        self._endpoint = f"{base}/storage/v1/object/{self._bucket}"
        self._client = client or httpx.Client(timeout=timeout_s)
        self._headers = {
            "apikey": service_role_key,
            "Authorization": f"Bearer {service_role_key}",
        }

    @property
    def endpoint(self) -> str:
        return self._endpoint

    @staticmethod
    def object_key(recording_id: str, extension: str) -> str:
        """Object key for one recording's original audio."""
        suffix = extension if extension.startswith(".") else f".{extension}"
        return f"{validate_recording_id(recording_id)}/original{suffix.lower()}"

    def upload(self, local_path: Path, object_key: str) -> str:
        content_type = mimetypes.guess_type(local_path.name)[0] or "application/octet-stream"
        headers = {
            **self._headers,
            "Content-Type": content_type,
            # Retries of the same upload overwrite instead of failing with 409.
            "x-upsert": "true",
        }
        try:
            response = self._client.post(
                f"{self._endpoint}/{object_key}",
                headers=headers,
                content=local_path.read_bytes(),
            )
        except (OSError, httpx.HTTPError) as exc:
            raise AudioStorageError(
                f"could not upload {object_key!r} to Supabase Storage: {exc}"
            ) from exc

        if response.status_code >= 400:
            raise AudioStorageError(
                f"Supabase Storage rejected {object_key!r} with HTTP "
                f"{response.status_code}: {response.text[:200]}"
            )

        _log.info("storage.uploaded", bucket=self._bucket, object_key=object_key)
        return object_key

    def delete(self, object_key: str) -> bool:
        """Delete one object; ``False`` means it was already gone."""
        try:
            response = self._client.delete(
                f"{self._endpoint}/{object_key}", headers=self._headers
            )
        except httpx.HTTPError as exc:
            raise AudioStorageError(
                f"could not delete {object_key!r} from Supabase Storage: {exc}"
            ) from exc

        if response.status_code == 404:
            return False
        if response.status_code >= 400:
            raise AudioStorageError(
                f"Supabase Storage rejected the delete of {object_key!r} with HTTP "
                f"{response.status_code}: {response.text[:200]}"
            )

        _log.info("storage.deleted", bucket=self._bucket, object_key=object_key)
        return True


def resolve_audio_storage(settings: Settings) -> SupabaseAudioStorage | None:
    """Build the storage adapter, or ``None`` when Supabase is not configured.

    A partially configured Supabase is an error: silently keeping audio only on a
    container filesystem would lose it on the next deploy.
    """
    has_url = bool((settings.supabase_url or "").strip())
    has_key = bool((settings.supabase_service_role_key or "").strip())
    if has_url and has_key:
        return SupabaseAudioStorage(
            supabase_url=settings.supabase_url or "",
            service_role_key=settings.supabase_service_role_key or "",
            bucket=settings.supabase_storage_bucket,
            timeout_s=settings.supabase_storage_timeout_s,
        )
    if has_url != has_key:
        missing = "SAMCI_SUPABASE_SERVICE_ROLE_KEY" if has_url else "SAMCI_SUPABASE_URL"
        raise ConfigurationError(
            f"Supabase Storage is partially configured; set {missing} or unset both values."
        )
    return None
