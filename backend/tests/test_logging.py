"""Structured logging emits one parseable JSON object per event."""

from __future__ import annotations

import json

import pytest
import structlog
from app.core.config import Settings
from app.core.logging import configure_logging
from pytest import CaptureFixture


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {"log_json": True, "log_level": "DEBUG"}
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_json_log_line_is_parseable(capsys: CaptureFixture[str]) -> None:
    configure_logging(_settings())

    structlog.get_logger("tests").info("foundation.ready", component="api", attempt=1)

    output = capsys.readouterr().out.strip()
    payload = json.loads(output)

    assert payload["event"] == "foundation.ready"
    assert payload["level"] == "info"
    assert payload["component"] == "api"
    assert payload["attempt"] == 1
    assert "timestamp" in payload


def test_context_variables_are_merged(capsys: CaptureFixture[str]) -> None:
    configure_logging(_settings())
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id="req-1")

    try:
        structlog.get_logger("tests").warning("request.slow", duration_ms=1500)
        payload = json.loads(capsys.readouterr().out.strip())
    finally:
        structlog.contextvars.clear_contextvars()

    assert payload["request_id"] == "req-1"
    assert payload["level"] == "warning"
    assert payload["duration_ms"] == 1500


def test_logs_can_be_routed_to_stderr(capsys: CaptureFixture[str]) -> None:
    import sys as _sys

    configure_logging(_settings(), stream=_sys.stderr)

    structlog.get_logger("cli").info("cli.result_written")

    captured = capsys.readouterr()
    assert "cli.result_written" in captured.err
    assert captured.out == ""


def test_console_rendering_is_not_json(capsys: CaptureFixture[str]) -> None:
    configure_logging(_settings(log_json=False))

    structlog.get_logger("tests").info("console.mode")

    output = capsys.readouterr().out
    assert "console.mode" in output
    with pytest.raises(json.JSONDecodeError):
        json.loads(output.strip())
