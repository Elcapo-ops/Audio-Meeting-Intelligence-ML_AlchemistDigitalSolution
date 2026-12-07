"""Redis connectivity for the API process.

The API itself never runs jobs; it needs Redis only to (a) report readiness and
(b) enqueue work once the pipeline module lands. Workers use the synchronous
client in :mod:`app.workers.queues` instead.
"""

from __future__ import annotations

import asyncio
import time

import structlog
from redis.asyncio import Redis

from app.core.config import Settings
from app.schemas.health import ComponentStatus

_log = structlog.get_logger("app.redis")


class RedisHealth:
    """Lazily-created async Redis client with a bounded readiness probe."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: Redis | None = None

    @property
    def client(self) -> Redis:
        if self._client is None:
            self._client = Redis.from_url(
                self._settings.redis_url,
                socket_timeout=self._settings.redis_socket_timeout,
                socket_connect_timeout=self._settings.redis_socket_timeout,
                decode_responses=True,
                health_check_interval=30,
            )
        return self._client

    async def check(self) -> ComponentStatus:
        """Ping Redis, returning a component status instead of raising."""
        started = time.perf_counter()
        timeout = self._settings.redis_socket_timeout
        try:
            await asyncio.wait_for(self.client.ping(), timeout=timeout)
        except TimeoutError:
            await self._discard()
            return ComponentStatus(
                name="redis",
                status="error",
                detail=f"ping timed out after {timeout:g}s",
            )
        except Exception as exc:  # connection refused, auth failure, DNS, ...
            await self._discard()
            return ComponentStatus(
                name="redis",
                status="error",
                detail=f"{type(exc).__name__}: {exc}"[:200],
            )

        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return ComponentStatus(name="redis", status="ok", detail="ping ok", latency_ms=latency_ms)

    async def _discard(self) -> None:
        """Drop a broken client so the next probe reconnects from scratch."""
        if self._client is None:
            return
        client, self._client = self._client, None
        try:
            await client.aclose()
        except Exception:  # pragma: no cover - best-effort cleanup
            _log.debug("redis.close_failed")

    async def aclose(self) -> None:
        await self._discard()
