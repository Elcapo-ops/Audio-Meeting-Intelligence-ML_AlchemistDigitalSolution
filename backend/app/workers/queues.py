"""Background queue definitions (RQ over Redis).

Queue names and namespacing live here so the API, the workers and the tests all
agree on them. Payloads carried by a job are identifiers only - audio and model
artifacts never travel through Redis.
"""

from __future__ import annotations

import redis as redis_lib
from rq import Queue

from app.core.config import Settings
from app.core.errors import ConfigurationError

QUEUE_PIPELINE = "pipeline"
QUEUE_ASR = "asr"
QUEUE_DIARIZE = "diarize"
QUEUE_NLP = "nlp"

DEFAULT_QUEUES: tuple[str, ...] = (QUEUE_PIPELINE, QUEUE_ASR, QUEUE_DIARIZE, QUEUE_NLP)

# Higher number = drained first. The orchestrator is cheap and unblocks work.
QUEUE_PRIORITIES: dict[str, int] = {
    QUEUE_PIPELINE: 10,
    QUEUE_ASR: 5,
    QUEUE_DIARIZE: 5,
    QUEUE_NLP: 1,
}

# A transcription stage may legitimately run for hours on CPU-only hardware;
# per-stage timeouts are applied when the pipeline module enqueues work.
DEFAULT_JOB_TIMEOUT_S = 3600


def qualified_queue_name(name: str, settings: Settings) -> str:
    """Redis key namespace, e.g. ``samci:pipeline``."""
    return f"{settings.queue_namespace}:{name}"


def describe_queues(settings: Settings) -> list[str]:
    return [qualified_queue_name(name, settings) for name in DEFAULT_QUEUES]


def get_redis_connection(settings: Settings) -> redis_lib.Redis:
    """Synchronous Redis connection used by RQ workers and enqueue calls."""
    return redis_lib.Redis.from_url(
        settings.redis_url,
        socket_timeout=settings.redis_socket_timeout,
        socket_connect_timeout=settings.redis_socket_timeout,
        health_check_interval=30,
        decode_responses=False,
    )


def get_queue(
    name: str,
    settings: Settings,
    *,
    connection: redis_lib.Redis | None = None,
) -> Queue:
    """Return an RQ queue for ``name``."""
    if name not in DEFAULT_QUEUES:
        raise ValueError(f"Unknown queue {name!r}. Known queues: {', '.join(DEFAULT_QUEUES)}.")
    if settings.queue_backend != "redis":
        raise ConfigurationError(
            "Background queues are disabled (QUEUE_BACKEND must be 'redis' to enqueue work).",
            details={"queue_backend": settings.queue_backend},
        )
    return Queue(
        name=qualified_queue_name(name, settings),
        connection=connection or get_redis_connection(settings),
        default_timeout=DEFAULT_JOB_TIMEOUT_S,
    )


def ping_queue_backend(settings: Settings) -> bool:
    """Synchronous Redis ping, used by worker startup and tests."""
    try:
        get_redis_connection(settings).ping()
    except Exception:
        return False
    return True
