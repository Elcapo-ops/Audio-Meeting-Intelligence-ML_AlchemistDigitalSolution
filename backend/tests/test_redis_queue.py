"""Redis/RQ wiring tests.

They need a running Redis:

    SAMCI_TEST_REDIS_URL=redis://127.0.0.1:6379/15 \
        ./.venv/Scripts/python.exe -m pytest tests/test_redis_queue.py -q

Without the variable the module skips, so the default suite stays offline.
The worker test enqueues a tiny function and runs a burst ``SimpleWorker``,
which proves RQ can serialise, import and execute jobs on this host.
"""

from __future__ import annotations

import os

import pytest
from app.core.config import Settings
from app.workers.queues import (
    QUEUE_PIPELINE,
    describe_queues,
    get_queue,
    ping_queue_backend,
)

REDIS_URL = (os.environ.get("SAMCI_TEST_REDIS_URL") or "").strip()
pytestmark = pytest.mark.skipif(not REDIS_URL, reason="SAMCI_TEST_REDIS_URL is not set")


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        queue_backend="redis",
        redis_url=REDIS_URL,
    )


def _echo(value: str) -> str:
    """Module-level so RQ can import it in the worker."""
    return value


def test_redis_ping() -> None:
    assert ping_queue_backend(_settings()) is True


def test_queue_names_are_namespaced() -> None:
    settings = _settings()
    assert describe_queues(settings) == [
        "samci:pipeline",
        "samci:asr",
        "samci:diarize",
        "samci:nlp",
    ]
    assert get_queue(QUEUE_PIPELINE, settings).name == "samci:pipeline"


def test_worker_executes_an_enqueued_job() -> None:
    from rq import SimpleWorker

    queue = get_queue(QUEUE_PIPELINE, _settings())
    queue.empty()
    job = queue.enqueue(_echo, "hello", job_timeout=30)

    worker = SimpleWorker([queue], connection=queue.connection)
    worker.work(burst=True)

    job.refresh()
    assert job.is_finished
    assert job.return_value() == "hello"
    queue.empty()


def test_rq_job_runner_uses_a_stable_job_id() -> None:
    from app.services.jobs import RQJobRunner
    from rq.job import Job

    queue = get_queue(QUEUE_PIPELINE, _settings())
    queue.empty()
    runner = RQJobRunner(_settings(), queue=queue)

    job_id = runner.submit("m-redis-1")

    assert job_id == "meeting-m-redis-1"
    job = Job.fetch(job_id, connection=queue.connection)
    assert job.get_status(refresh=True) in {"queued", "deferred", "scheduled"}
    queue.empty()
