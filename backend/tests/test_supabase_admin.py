"""Supabase Storage bucket provisioning tests (httpx MockTransport)."""

from __future__ import annotations

import json

import httpx
import pytest
from app.storage.supabase_admin import SupabaseAdminError, ensure_bucket

URL = "https://project.supabase.co"
KEY = "service-role-key"


def _ensure(handler, bucket: str = "meeting-audio") -> str:
    return ensure_bucket(
        supabase_url=URL,
        service_role_key=KEY,
        bucket=bucket,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_bucket_is_created_with_service_headers() -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return httpx.Response(200, json={"name": "meeting-audio"})

    assert _ensure(handler) == "created"
    request = captured["request"]
    assert request.method == "POST"
    assert request.url.path == "/storage/v1/bucket"
    assert request.headers["apikey"] == KEY
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {
        "id": "meeting-audio",
        "name": "meeting-audio",
        "public": False,
    }


def test_existing_bucket_is_reported_as_exists() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="The resource already exists")

    assert _ensure(handler) == "exists"


def test_conflict_is_reported_as_exists() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, text="conflict")

    assert _ensure(handler) == "exists"


def test_provider_errors_are_raised() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    with pytest.raises(SupabaseAdminError, match="HTTP 500"):
        _ensure(handler)


def test_missing_credentials_are_rejected() -> None:
    with pytest.raises(SupabaseAdminError, match="service role key is empty"):
        ensure_bucket(supabase_url=URL, service_role_key=" ", bucket="meeting-audio")
    with pytest.raises(SupabaseAdminError, match="URL is empty"):
        ensure_bucket(supabase_url=" ", service_role_key=KEY, bucket="meeting-audio")
