"""Integration tests for the PostgreSQL meeting repository.

They need a live PostgreSQL database:

    SAMCI_TEST_DATABASE_URL=postgresql://samci:samci@127.0.0.1:5433/samci_test \
        ./.venv/Scripts/python.exe -m pytest tests/test_postgres_repository.py -q

Without the variable the whole module skips, so the default suite stays offline.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from app.domain.meeting import MeetingRecord, MeetingStatus, ProcessingStage
from app.repositories.postgres_meetings import PostgresMeetingRepository

DSN = (os.environ.get("SAMCI_TEST_DATABASE_URL") or "").strip()
pytestmark = pytest.mark.skipif(not DSN, reason="SAMCI_TEST_DATABASE_URL is not set")

TABLE = "qa_meetings"


def _record(meeting_id: str = "m-pg-1", **overrides: object) -> MeetingRecord:
    created = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    base: dict[str, object] = {
        "meeting_id": meeting_id,
        "recording_id": meeting_id,
        "filename": f"{meeting_id}.wav",
        "sha256": f"sha-{meeting_id}",
        "size_bytes": 2048,
        "status": MeetingStatus.QUEUED,
        "stage": ProcessingStage.UPLOADED,
        "warnings": ("first warning",),
        "metrics": {"counts": {"speaker_count": 2}},
        "created_at": created,
        "updated_at": created,
    }
    base.update(overrides)
    return MeetingRecord(**base)  # type: ignore[arg-type]


@pytest.fixture()
def repo() -> PostgresMeetingRepository:
    repository = PostgresMeetingRepository(database_url=DSN, table=TABLE)
    repository.ensure_schema()
    with psycopg.connect(DSN) as connection:
        connection.execute(f"TRUNCATE {TABLE}")
    return repository


def test_save_get_roundtrip_preserves_json_fields(repo: PostgresMeetingRepository) -> None:
    original = _record(metrics={"counts": {"speaker_count": 2}}, warnings=("a", "b"))

    repo.save(original)
    loaded = repo.get(original.meeting_id)

    assert loaded is not None
    assert loaded.metrics == {"counts": {"speaker_count": 2}}
    assert loaded.warnings == ("a", "b")
    assert loaded.status is MeetingStatus.QUEUED
    assert loaded.stage is ProcessingStage.UPLOADED
    assert int(loaded.created_at.timestamp()) == int(original.created_at.timestamp())


def test_save_is_an_upsert(repo: PostgresMeetingRepository) -> None:
    repo.save(_record())
    updated = _record(
        status=MeetingStatus.COMPLETED,
        stage=ProcessingStage.DONE,
        progress=100,
        attempts=1,
    )

    repo.save(updated)

    loaded = repo.get("m-pg-1")
    assert loaded is not None
    assert loaded.status is MeetingStatus.COMPLETED
    assert loaded.progress == 100
    items, total = repo.list_meetings()
    assert total == 1 and len(items) == 1


def test_claim_is_atomic_and_bumps_attempts(repo: PostgresMeetingRepository) -> None:
    repo.save(_record())

    claimed = repo.claim("m-pg-1", max_attempts=2)
    assert claimed is not None
    assert claimed.status is MeetingStatus.PROCESSING
    assert claimed.stage is ProcessingStage.PREPROCESSING
    assert claimed.attempts == 1
    assert claimed.error is None
    assert claimed.started_at is not None

    # A second claim while processing is refused.
    assert repo.claim("m-pg-1", max_attempts=2) is None


def test_claim_refuses_a_failed_meeting_after_the_budget(
    repo: PostgresMeetingRepository,
) -> None:
    repo.save(_record(status=MeetingStatus.FAILED, attempts=2))

    assert repo.claim("m-pg-1", max_attempts=2) is None


def test_claim_allows_a_retryable_failed_meeting(repo: PostgresMeetingRepository) -> None:
    repo.save(_record(status=MeetingStatus.FAILED, attempts=1, error="RuntimeError: boom"))

    claimed = repo.claim("m-pg-1", max_attempts=2)

    assert claimed is not None
    assert claimed.attempts == 2
    assert claimed.error is None


def test_completed_meetings_are_never_claimed(repo: PostgresMeetingRepository) -> None:
    repo.save(_record(status=MeetingStatus.COMPLETED, attempts=1, progress=100))

    assert repo.claim("m-pg-1", max_attempts=5) is None


def test_find_active_by_sha256_ignores_completed(repo: PostgresMeetingRepository) -> None:
    repo.save(_record("queued", sha256="dup"))
    repo.save(_record("done", sha256="dup", status=MeetingStatus.COMPLETED))

    found = repo.find_active_by_sha256("dup")

    assert found is not None
    assert found.meeting_id == "queued"
    assert repo.find_active_by_sha256("missing") is None


def test_list_meetings_filters_search_and_paginates(
    repo: PostgresMeetingRepository,
) -> None:
    created = datetime(2026, 1, 1, tzinfo=UTC)
    repo.save(_record("a", filename="alpha.wav", created_at=created))
    repo.save(
        _record(
            "b",
            filename="beta.wav",
            title="Quarterly planning",
            created_at=created + timedelta(hours=1),
        )
    )
    repo.save(
        _record(
            "c",
            filename="gamma.wav",
            status=MeetingStatus.COMPLETED,
            created_at=created + timedelta(hours=2),
        )
    )

    items, total = repo.list_meetings(statuses=[MeetingStatus.QUEUED], limit=10)
    assert total == 2
    assert {item.meeting_id for item in items} == {"a", "b"}

    items, total = repo.list_meetings(search="quarterly", limit=10)
    assert total == 1
    assert items[0].meeting_id == "b"

    page, total = repo.list_meetings(limit=1, offset=1, order="asc")
    assert total == 3
    assert len(page) == 1


def test_delete_reports_whether_a_row_existed(repo: PostgresMeetingRepository) -> None:
    repo.save(_record())

    assert repo.delete("m-pg-1") is True
    assert repo.delete("m-pg-1") is False
    assert repo.get("m-pg-1") is None
