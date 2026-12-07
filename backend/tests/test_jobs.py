"""Job dispatch tests: duplicate prevention and the inline runner."""

from __future__ import annotations

import threading
from typing import Any

from app.core.config import Settings
from app.services.jobs import InlineJobRunner, RQJobRunner, resolve_job_runner


class FakeJob:
    def __init__(self, status: str) -> None:
        self.status = status
        self.refreshed = False

    def get_status(self, refresh: bool = False) -> str:
        self.refreshed = refresh
        return self.status


class FakeQueue:
    def __init__(self) -> None:
        self.connection = object()
        self.enqueued: list[dict[str, Any]] = []

    def enqueue(self, func, *args, **kwargs):
        self.enqueued.append({"func": func, "args": args, "kwargs": kwargs})
        return None


def redis_settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        data_dir=tmp_path,
        queue_backend="redis",
        job_max_attempts=3,
        supabase_url=None,
        supabase_service_role_key=None,
    )


def test_rq_enqueue_is_deduplicated_by_job_id(tmp_path) -> None:
    queue = FakeQueue()
    active = FakeJob("started")
    runner = RQJobRunner(
        redis_settings(tmp_path), queue=queue, fetch_job=lambda job_id, conn: active
    )

    job_id = runner.submit("m1")

    assert job_id == "meeting-m1"
    assert queue.enqueued == []


def test_rq_enqueue_creates_a_retrying_job(tmp_path) -> None:
    queue = FakeQueue()
    runner = RQJobRunner(
        redis_settings(tmp_path), queue=queue, fetch_job=lambda job_id, conn: None
    )

    assert runner.submit("m1") == "meeting-m1"

    job = queue.enqueued[0]
    assert job["args"] == ("m1",)
    assert job["kwargs"]["job_id"] == "meeting-m1"
    assert job["kwargs"]["retry"].max == 2  # job_max_attempts - 1
    assert job["func"].__name__ == "run_meeting_pipeline"


def test_a_finished_job_does_not_block_a_new_run(tmp_path) -> None:
    queue = FakeQueue()
    finished = FakeJob("finished")
    runner = RQJobRunner(
        redis_settings(tmp_path), queue=queue, fetch_job=lambda job_id, conn: finished
    )

    runner.submit("m1")

    assert len(queue.enqueued) == 1
    assert finished.refreshed is True


def test_inline_runner_runs_the_task_off_the_request_thread(tmp_path) -> None:
    done = threading.Event()
    threads: list[str] = []

    def task(meeting_id: str) -> None:
        threads.append(threading.current_thread().name)
        done.set()

    runner = InlineJobRunner(task, max_workers=1)
    job_id = runner.submit("m1")

    assert job_id.startswith("inline-")
    assert done.wait(5)
    assert threads[0] != threading.current_thread().name


def test_resolve_job_runner_uses_inline_without_redis(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        data_dir=tmp_path,
        queue_backend="inline",
    )
    runner = resolve_job_runner(settings, task=lambda meeting_id: None)
    assert isinstance(runner, InlineJobRunner)
