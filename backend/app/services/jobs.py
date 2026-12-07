"""Job dispatch for the meeting pipeline.

Two implementations behind one protocol:

* :class:`RQJobRunner` enqueues ``run_meeting_pipeline`` on the Redis-backed RQ
  queue. Only the meeting id travels through Redis; audio stays on disk/object
  storage. The job id is derived from the meeting id, so enqueueing the same
  meeting twice cannot create a second queued job.
* :class:`InlineJobRunner` runs the pipeline on a small thread pool. It exists
  for development and tests (``SAMCI_QUEUE_BACKEND=inline``); the HTTP request
  still returns immediately, and model inference never runs in the request.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

import structlog

from app.core.config import Settings

_log = structlog.get_logger("app.services.jobs")


class JobRunner(Protocol):
    def submit(self, meeting_id: str) -> str:
        """Queue one meeting and return its job id."""


class InlineJobRunner:
    """Thread-pool runner used when no Redis is available."""

    def __init__(self, task: Callable[[str], Any], *, max_workers: int = 2) -> None:
        self._task = task
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="samci-pipeline"
        )

    def submit(self, meeting_id: str) -> str:
        job_id = f"inline-{uuid.uuid4().hex}"
        self._executor.submit(self._run, meeting_id, job_id)
        return job_id

    def _run(self, meeting_id: str, job_id: str) -> None:
        try:
            self._task(meeting_id)
        except Exception:
            # The pipeline already persisted the failure; this only stops the
            # exception from being re-raised inside a worker thread.
            _log.exception("job.inline_failed", meeting_id=meeting_id, job_id=job_id)


class RQJobRunner:
    """Enqueue the pipeline on the ``pipeline`` RQ queue."""

    ACTIVE_JOB_STATUSES = frozenset(
        {"queued", "started", "deferred", "scheduled", "stopped"}
    )

    def __init__(
        self,
        settings: Settings,
        *,
        queue: Any | None = None,
        fetch_job: Callable[[str, Any], Any] | None = None,
    ) -> None:
        if queue is None:
            from app.workers.queues import QUEUE_PIPELINE, get_queue

            queue = get_queue(QUEUE_PIPELINE, settings)
        self._settings = settings
        self._queue = queue
        self._fetch_job = fetch_job

    @staticmethod
    def job_id_for(meeting_id: str) -> str:
        return f"meeting-{meeting_id}"

    def submit(self, meeting_id: str) -> str:
        job_id = self.job_id_for(meeting_id)
        if self._already_active(job_id):
            _log.info("job.already_queued", meeting_id=meeting_id, job_id=job_id)
            return job_id

        from rq import Retry

        from app.workers.jobs import run_meeting_pipeline
        from app.workers.queues import DEFAULT_JOB_TIMEOUT_S

        retries = max(0, self._settings.job_max_attempts - 1)
        self._queue.enqueue(
            run_meeting_pipeline,
            meeting_id,
            job_id=job_id,
            job_timeout=DEFAULT_JOB_TIMEOUT_S,
            retry=Retry(max=retries, interval=[10, 60]) if retries else None,
            result_ttl=3600,
            failure_ttl=86400,
        )
        return job_id

    def _already_active(self, job_id: str) -> bool:
        fetch = self._fetch_job
        if fetch is None:
            from rq.exceptions import NoSuchJobError
            from rq.job import Job

            def default_fetch(job_id: str, connection: Any) -> Any:
                try:
                    return Job.fetch(job_id, connection=connection)
                except NoSuchJobError:
                    return None

            fetch = default_fetch

        try:
            job = fetch(job_id, self._queue.connection)
        except Exception:  # a broken lookup must not block new work
            return False
        if job is None:
            return False
        try:
            return job.get_status(refresh=True) in self.ACTIVE_JOB_STATUSES
        except Exception:
            return False


def resolve_job_runner(
    settings: Settings, *, task: Callable[[str], Any] | None = None
) -> JobRunner:
    """Return the runner for the configured backend."""
    if settings.queue_backend == "redis":
        return RQJobRunner(settings)

    if task is None:
        from app.workers.jobs import run_meeting_pipeline

        task = run_meeting_pipeline
    return InlineJobRunner(task)
