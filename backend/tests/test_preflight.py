"""Preflight reporting: missing services must be named with the exact fix.

The network is mocked with ``httpx.MockTransport`` and the database/Redis
checks are driven by settings, so these tests stay offline.
"""

from __future__ import annotations

import httpx
import pytest
from app.core.config import Settings
from app.preflight import PreflightReport, _dsn_problem, _redact_dsn, run_preflight

SUPABASE_URL = "https://qa-project.supabase.co"
SERVICE_KEY = "service-role-key"


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "app_env": "test",
        "supabase_url": None,
        "supabase_service_role_key": None,
        "database_url": None,
        "queue_backend": "inline",
        "hf_token": None,
        "diarization_backend": "none",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def _healthy_handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/rest/v1/":
        return httpx.Response(200, json={})
    if path == "/rest/v1/meeting_minutes":
        return httpx.Response(200, json=[])
    if path == "/storage/v1/bucket/meeting-audio":
        return httpx.Response(200, json={"id": "meeting-audio", "public": False})
    if path == "/api/whoami-v2":
        return httpx.Response(200, json={"name": "qa-user"})
    if path.endswith("/config.yaml"):
        return httpx.Response(200, text="version: 3.1.0\n")
    return httpx.Response(404, text="unexpected")


def _names(report: PreflightReport) -> set[str]:
    return {check.name for check in report.checks}


def test_unconfigured_settings_report_what_is_missing() -> None:
    report = run_preflight(_settings(), http_client=_client(_healthy_handler))

    assert report.ok is False
    assert "database" in _names(report)
    assert report.by_name["database"].status == "missing"
    assert "SAMCI_DATABASE_URL" in report.by_name["database"].detail
    assert report.by_name["supabase API"].status == "missing"
    # inline queue and disabled diarization are informational, not failures.
    assert report.by_name["redis"].status == "disabled"
    assert report.by_name["hugging face token"].status == "disabled"
    assert {check.name for check in report.failures} == {"database", "supabase API"}


def test_healthy_supabase_and_hf_checks_pass() -> None:
    settings = _settings(
        supabase_url=SUPABASE_URL,
        supabase_service_role_key=SERVICE_KEY,
        hf_token="hf_read_token",
        diarization_backend="pyannote",
    )

    report = run_preflight(settings, http_client=_client(_healthy_handler))

    assert report.by_name["supabase API"].status == "ok"
    assert report.by_name["storage bucket"].status == "ok"
    assert report.by_name["minutes REST table"].status == "ok"
    assert report.by_name["hugging face token"].status == "ok"
    assert report.by_name["hugging face token"].required is True


def test_missing_bucket_and_gated_model_are_reported_with_fixes() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/rest/v1/":
            return httpx.Response(200, json={})
        if path == "/rest/v1/meeting_minutes":
            return httpx.Response(200, json=[])
        if path.startswith("/storage/v1/bucket/"):
            return httpx.Response(404, json={"error": "Bucket not found"})
        if path == "/api/whoami-v2":
            return httpx.Response(200, json={"name": "qa-user"})
        if path.endswith("/config.yaml"):
            return httpx.Response(403, text="gated")
        return httpx.Response(404)

    settings = _settings(
        supabase_url=SUPABASE_URL,
        supabase_service_role_key=SERVICE_KEY,
        hf_token="hf_read_token",
        diarization_backend="pyannote",
    )

    report = run_preflight(settings, http_client=_client(handler))

    bucket = report.by_name["storage bucket"]
    assert bucket.status == "missing"
    assert bucket.fix is not None and "--storage-only" in bucket.fix

    token = report.by_name["hugging face token"]
    assert token.status == "error"
    assert "gated" in token.detail
    assert token.fix is not None and "huggingface.co/pyannote" in token.fix

    rendered = report.render()
    assert "fix: python scripts/init_supabase.py --storage-only" in rendered
    assert "required check(s) failed" in rendered


def test_rejected_service_key_names_the_variable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/v1/":
            return httpx.Response(401, text="Invalid API key")
        return httpx.Response(404)

    settings = _settings(supabase_url=SUPABASE_URL, supabase_service_role_key="wrong")

    report = run_preflight(settings, http_client=_client(handler))

    api = report.by_name["supabase API"]
    assert api.status == "error"
    assert "SAMCI_SUPABASE_SERVICE_ROLE_KEY" in (api.fix or "")


def test_render_says_when_everything_required_is_ready() -> None:
    report = PreflightReport(())
    assert report.ok is True
    assert "All required services" in report.render()


def test_connection_strings_are_reported_without_the_password() -> None:
    redacted = _redact_dsn("postgresql://postgres:super-secret@db.qa.supabase.co:5432/postgres")

    assert "super-secret" not in redacted
    assert redacted == "postgresql://postgres@db.qa.supabase.co:5432/postgres"


def test_direct_supabase_host_is_explained_as_ipv6_only() -> None:
    problem = _dsn_problem("postgresql://postgres:pw@db.qa.supabase.co:5432/postgres")

    assert problem is not None
    detail, fix = problem
    assert "IPv6-only" in detail
    assert "pooler" in fix


def test_pooler_host_has_no_extra_hint() -> None:
    assert (
        _dsn_problem(
            "postgresql://postgres.qa:pw@aws-0-eu-central-1.pooler.supabase.com:5432/postgres"
        )
        is None
    )


@pytest.mark.parametrize("backend", ["none", "pyannote"])
def test_worker_and_redis_checks_do_not_require_a_live_server(backend: str) -> None:
    report = run_preflight(
        _settings(queue_backend="inline", diarization_backend=backend),
        http_client=_client(_healthy_handler),
    )

    assert report.by_name["redis"].status == "disabled"
    assert report.by_name["redis"].required is False
