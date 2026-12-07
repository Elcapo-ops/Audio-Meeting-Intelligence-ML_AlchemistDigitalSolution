"""Settings parsing and security posture."""

from __future__ import annotations

import pytest
from app.core.config import Settings
from pydantic import ValidationError


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)


def test_cors_origins_are_split_trimmed_and_deduplicated() -> None:
    settings = _settings(
        cors_origins=" http://localhost:3000 , http://localhost:3000/ ,https://app.example "
    )

    assert settings.cors_origin_list == ["http://localhost:3000", "https://app.example"]


def test_wildcard_origin_is_rejected() -> None:
    with pytest.raises(ValidationError, match=r"CORS_ORIGINS must not contain"):
        _settings(cors_origins="*")


def test_origin_without_scheme_is_rejected() -> None:
    with pytest.raises(ValidationError, match="must start with http"):
        _settings(cors_origins="localhost:3000")


def test_empty_origin_list_is_rejected() -> None:
    with pytest.raises(ValidationError, match="at least one origin"):
        _settings(cors_origins=" , ")


def test_debug_is_forbidden_in_production() -> None:
    with pytest.raises(ValidationError, match="DEBUG must be false"):
        _settings(app_env="production", debug=True)


def test_production_without_debug_is_accepted() -> None:
    settings = _settings(app_env="production")

    assert settings.is_production is True


def test_log_level_is_case_insensitive() -> None:
    assert _settings(log_level="debug").log_level == "DEBUG"


def test_invalid_log_level_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _settings(log_level="LOUD")


def test_port_bounds_are_validated() -> None:
    with pytest.raises(ValidationError):
        _settings(port=70_000)


def test_mime_list_is_normalised() -> None:
    settings = _settings(allowed_audio_mime_types=" AUDIO/MPEG , audio/wav ")

    assert settings.allowed_audio_mime_list == ["audio/mpeg", "audio/wav"]


def test_safe_summary_contains_no_secrets() -> None:
    settings = _settings(
        supabase_url="https://project.supabase.co",
        supabase_service_role_key="super-secret-value",
        database_url="postgresql://user:pass@host:5432/db",
    )

    summary = settings.safe_summary()

    assert summary["supabase_configured"] is True
    assert "super-secret-value" not in str(summary)
    assert "pass" not in str(summary)
    assert "supabase_service_role_key" not in summary


def test_env_file_is_optional() -> None:
    # The foundation must boot with no .env at all.
    assert _settings().app_env == "development"
