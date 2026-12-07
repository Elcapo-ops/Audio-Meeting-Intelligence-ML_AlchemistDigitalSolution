"""Structured logging configuration.

One line per event, JSON in every environment except when console output is
requested (``LOG_JSON=false`` for human-readable local development). Request and
job identifiers are attached through ``structlog.contextvars`` by the middleware
and the workers, so a log line can always be traced back to a request or a job.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from typing import TextIO

import structlog

from app.core.config import Settings


class _DynamicStream:
    """A stream proxy that resolves the target stream at write time.

    CLI entrypoints must keep stdout valid JSON, so their logs go to stderr.
    Binding the logger to ``sys.stderr`` directly captures the stream object
    that exists at configuration time; under pytest (or any host that swaps
    and closes streams) later writes would hit a closed file. Resolving
    ``sys.stderr`` on every write keeps the sink alive.
    """

    # ``__weakref__`` is required: structlog keys its write locks by a weak
    # reference to the sink object.
    __slots__ = ("_factory", "__weakref__")

    def __init__(self, factory: Callable[[], TextIO]) -> None:
        self._factory = factory

    @property
    def _stream(self) -> TextIO:
        return self._factory()

    def write(self, data: str) -> int:
        return self._stream.write(data)

    def flush(self) -> None:
        self._stream.flush()

    def isatty(self) -> bool:
        try:
            return self._stream.isatty()
        except (AttributeError, ValueError):
            return False

    def fileno(self) -> int:
        return self._stream.fileno()

    def close(self) -> None:
        """Never close the underlying stream; it is owned by the process."""


def stderr_stream() -> TextIO:
    """A stderr sink that follows the process' current ``sys.stderr``."""
    return _DynamicStream(lambda: sys.stderr)


def stdout_stream() -> TextIO:
    """A stdout sink that follows the process' current ``sys.stdout``."""
    return _DynamicStream(lambda: sys.stdout)


def configure_logging(settings: Settings, *, stream: TextIO | None = None) -> None:
    """Configure stdlib logging and structlog for the whole process.

    ``stream`` defaults to a sink that follows the process' current
    ``sys.stdout``. CLI entrypoints pass stderr so their stdout stays valid
    JSON and can be piped or redirected.

    Safe to call more than once (tests do): ``force=True`` replaces existing
    handlers instead of stacking them.
    """
    level = logging.getLevelName(settings.log_level)
    sink = stream or stdout_stream()

    logging.basicConfig(
        format="%(message)s",
        stream=sink,
        level=level,
        force=True,
    )

    shared_processors: list[structlog.typing.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
    ]

    if settings.log_json:
        renderer: structlog.typing.Processor = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=sink.isatty())

    structlog.configure(
        processors=[*shared_processors, structlog.processors.format_exc_info, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(file=sink),
        # Reconfiguration must take effect (tests and the worker entrypoint both
        # configure logging independently), so loggers are not cached.
        cache_logger_on_first_use=False,
    )

    # The request middleware emits one structured line per request; uvicorn's
    # own access log would duplicate it without the request id.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
