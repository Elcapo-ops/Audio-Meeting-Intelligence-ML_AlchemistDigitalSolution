"""RQ job entrypoints.

RQ serialises the function path and its arguments, so the job body must be
importable at module level and must only receive primitives (the meeting id).
Settings and models are resolved inside the function, in the worker process, so
torch objects are never pickled across the queue.
"""

from __future__ import annotations

from typing import Any

import structlog

_log = structlog.get_logger("app.workers.jobs")


def run_meeting_pipeline(meeting_id: str) -> dict[str, Any]:
    """Process one meeting end to end. Returns a small, serialisable summary."""
    from app.core.config import get_settings
    from app.services.pipeline import MeetingPipeline

    settings = get_settings()
    pipeline = MeetingPipeline.from_settings(settings)
    record = pipeline.run(meeting_id)
    return {
        "meeting_id": record.meeting_id,
        "status": record.status.value,
        "stage": record.stage.value,
        "progress": record.progress,
        "attempts": record.attempts,
        "error": record.error,
    }
