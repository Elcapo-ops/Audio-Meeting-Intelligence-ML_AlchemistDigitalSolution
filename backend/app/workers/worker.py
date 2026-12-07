"""RQ worker entrypoint.

Run from ``backend/``::

    python -m app.workers.worker

Notes
-----
* ``SimpleWorker`` is used deliberately: it does not fork and therefore works on
  Windows, where the default ``Worker`` relies on ``os.fork`` / SIGALRM for
  timeouts. The trade-off is that a hung job is not force-killed; per-stage
  timeouts are enforced by the pipeline itself.
* Models and database sessions are imported inside job functions (not at module
  import) so torch objects are never pickled across the process boundary.
"""

from __future__ import annotations

import sys

import structlog
from rq import SimpleWorker

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.workers.queues import DEFAULT_QUEUES, get_queue, get_redis_connection


def main() -> int:
    settings = get_settings()
    configure_logging(settings)
    log = structlog.get_logger("worker")

    if settings.queue_backend != "redis":
        log.error(
            "worker.disabled",
            reason="QUEUE_BACKEND must be 'redis' to run a worker",
            queue_backend=settings.queue_backend,
        )
        return 2

    connection = get_redis_connection(settings)
    try:
        connection.ping()
    except Exception as exc:
        log.error(
            "worker.redis_unavailable",
            redis_url=settings.redis_url,
            error=f"{type(exc).__name__}: {exc}",
            hint=(
                "Start Redis (Memurai or Docker) or keep QUEUE_BACKEND=inline "
                "and run the API without a worker."
            ),
        )
        return 1

    queues = [get_queue(name, settings, connection=connection) for name in DEFAULT_QUEUES]
    log.info(
        "worker.started",
        queues=[queue.name for queue in queues],
        redis_url=settings.redis_url,
    )

    worker = SimpleWorker(queues, connection=connection)
    worker.work(with_scheduler=False, logging_level=settings.log_level)
    return 0


if __name__ == "__main__":
    sys.exit(main())
