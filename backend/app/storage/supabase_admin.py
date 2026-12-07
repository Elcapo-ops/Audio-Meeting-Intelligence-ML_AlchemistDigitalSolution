"""Administrative Supabase Storage calls.

The application only uploads/deletes objects; creating the bucket is a one-time
setup step. :func:`ensure_bucket` makes that step idempotent so it can run on
every deploy without failing when the bucket already exists.

Only ``httpx`` is used. The service-role key is sent as a header and is never
logged.
"""

from __future__ import annotations

import httpx


class SupabaseAdminError(Exception):
    """Creating or inspecting a storage bucket failed."""


def ensure_bucket(
    *,
    supabase_url: str,
    service_role_key: str,
    bucket: str,
    timeout_s: float = 30.0,
    client: httpx.Client | None = None,
) -> str:
    """Create the bucket when missing.

    Returns ``"created"`` or ``"exists"``. A non-idempotent failure (auth,
    network, quota) raises :class:`SupabaseAdminError`.
    """
    base = supabase_url.strip().rstrip("/")
    if not base:
        raise SupabaseAdminError("Supabase URL is empty")
    if not service_role_key.strip():
        raise SupabaseAdminError("Supabase service role key is empty")
    if not bucket.strip():
        raise SupabaseAdminError("Supabase storage bucket is empty")

    headers = {
        "apikey": service_role_key,
        "Authorization": f"Bearer {service_role_key}",
        "Content-Type": "application/json",
    }
    http = client or httpx.Client(timeout=timeout_s)
    try:
        response = http.post(
            f"{base}/storage/v1/bucket",
            headers=headers,
            json={"id": bucket, "name": bucket, "public": False},
        )
    except httpx.HTTPError as exc:
        raise SupabaseAdminError(f"could not reach Supabase Storage: {exc}") from exc

    if response.status_code in (200, 201):
        return "created"

    body = response.text.lower()
    if response.status_code == 409 or (
        response.status_code == 400 and ("exist" in body or "duplicate" in body)
    ):
        return "exists"

    raise SupabaseAdminError(
        f"Supabase Storage rejected bucket {bucket!r} with HTTP "
        f"{response.status_code}: {response.text[:200]}"
    )
