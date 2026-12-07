"""Use-case tests for MeetingService (real service, faked boundaries)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    DependencyUnavailableError,
    InvalidInputError,
    NotFoundError,
)
from app.domain.intent import IntentLabel
from app.domain.meeting import MeetingRecord, MeetingStatus, ProcessingStage
from app.domain.mom import MomInput, MomSegment
from app.ml.errors import CorruptedAudioError
from app.repositories.analysis import LocalAnalysisRepository
from app.repositories.meetings import LocalMeetingRepository
from app.repositories.minutes import LocalMinutesRepository
from app.services.ingestion import IngestionResult
from app.services.meetings import MeetingService
from app.services.mom import MomConfig, MomService
from app.storage.supabase_storage import AudioStorageError

NOW = datetime(2026, 3, 1, 9, 0, tzinfo=UTC)
AUDIO = b"ID3-fake-mp3-bytes"


class FakeIngestion:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.fail = False
        self.calls: list[dict[str, Any]] = []

    def ingest_bytes(
        self,
        data: bytes,
        *,
        filename: str,
        declared_mime_type: str | None = None,
        recording_id: str | None = None,
    ) -> IngestionResult:
        self.calls.append(
            {"filename": filename, "recording_id": recording_id, "size": len(data)}
        )
        if self.fail:
            raise CorruptedAudioError("The uploaded file is not valid audio.")
        rid = recording_id or "rid"
        original = self.root / rid / f"original{Path(filename).suffix.lower()}"
        original.parent.mkdir(parents=True, exist_ok=True)
        original.write_bytes(data)
        return IngestionResult(
            recording_id=rid,
            original_path=original,
            metadata_path=original.parent / "metadata.json",
            preprocessed=SimpleNamespace(duration_s=12.5, warnings=("short recording",)),
        )


class FakeJobs:
    def __init__(self) -> None:
        self.submitted: list[str] = []
        self.fail = False

    def submit(self, meeting_id: str) -> str:
        if self.fail:
            raise RuntimeError("redis is down")
        self.submitted.append(meeting_id)
        return f"meeting-{meeting_id}"


class FakeStorage:
    def __init__(self) -> None:
        self.uploaded: list[tuple[Path, str]] = []
        self.deleted: list[str] = []
        self.fail_upload = False
        self.fail_delete = False

    @staticmethod
    def object_key(recording_id: str, extension: str) -> str:
        return f"{recording_id}/original{extension}"

    def upload(self, local_path: Path, object_key: str) -> str:
        if self.fail_upload:
            raise AudioStorageError("bucket unavailable")
        self.uploaded.append((local_path, object_key))
        return object_key

    def delete(self, object_key: str) -> bool:
        if self.fail_delete:
            raise AudioStorageError("bucket unavailable")
        self.deleted.append(object_key)
        return True


class Env:
    def __init__(self, tmp_path: Path, *, storage: FakeStorage | None = None) -> None:
        self.settings = Settings(
            _env_file=None,
            app_env="test",
            log_json=False,
            queue_backend="inline",
            data_dir=tmp_path,
            max_upload_mb=1,
            supabase_url=None,
            supabase_service_role_key=None,
        )
        self.repository = LocalMeetingRepository(tmp_path / "meetings")
        self.analysis = LocalAnalysisRepository(self.settings.recordings_dir)
        self.minutes = LocalMinutesRepository(self.settings.recordings_dir)
        self.ingestion = FakeIngestion(self.settings.recordings_dir)
        self.jobs = FakeJobs()
        self.storage = storage
        self.service = MeetingService(
            settings=self.settings,
            repository=self.repository,
            ingestion=self.ingestion,
            jobs=self.jobs,
            analysis=self.analysis,
            minutes=self.minutes,
            storage=storage,
            clock=lambda: NOW,
        )


@pytest.fixture()
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def make_record(
    meeting_id: str = "m1",
    *,
    filename: str = "weekly.mp3",
    status: MeetingStatus = MeetingStatus.QUEUED,
    sha256: str = "abc",
    created_at: datetime = NOW,
    stage: ProcessingStage = ProcessingStage.UPLOADED,
) -> MeetingRecord:
    return MeetingRecord(
        meeting_id=meeting_id,
        recording_id=meeting_id,
        filename=filename,
        sha256=sha256,
        size_bytes=len(AUDIO),
        status=status,
        stage=stage,
        duration_s=12.5,
        created_at=created_at,
        updated_at=created_at,
    )


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------


def test_analyze_stores_audio_creates_record_and_queues(tmp_path: Path) -> None:
    storage = FakeStorage()
    env = Env(tmp_path, storage=storage)

    outcome = env.service.analyze_upload(
        data=AUDIO,
        filename="weekly.mp3",
        declared_mime_type="audio/mpeg",
        title="Sync",
        description="Roadmap review",
    )

    assert outcome.duplicate is False
    assert outcome.job_id == f"meeting-{outcome.meeting.meeting_id}"
    assert outcome.meeting.status is MeetingStatus.QUEUED
    assert outcome.meeting.title == "Sync"
    assert outcome.meeting.description == "Roadmap review"
    assert outcome.meeting.duration_s == 12.5
    assert outcome.meeting.warnings == ("short recording",)
    assert outcome.meeting.storage_backend == "supabase"
    assert outcome.meeting.audio_object_key.endswith("/original.mp3")
    assert storage.uploaded[0][1] == outcome.meeting.audio_object_key
    assert env.jobs.submitted == [outcome.meeting.meeting_id]

    stored = env.repository.get(outcome.meeting.meeting_id)
    assert stored is not None
    assert stored.job_id == outcome.job_id
    assert stored.sha256 == hashlib.sha256(AUDIO).hexdigest()


def test_identical_active_audio_is_not_queued_twice(env: Env) -> None:
    first = env.service.analyze_upload(data=AUDIO, filename="weekly.mp3")
    second = env.service.analyze_upload(data=AUDIO, filename="weekly-copy.mp3")

    assert second.duplicate is True
    assert second.meeting.meeting_id == first.meeting.meeting_id
    assert second.job_id == first.job_id
    assert len(env.jobs.submitted) == 1


def test_identical_audio_can_be_reanalysed_after_a_failure(env: Env) -> None:
    first = env.service.analyze_upload(data=AUDIO, filename="weekly.mp3")
    failed = first.meeting.advance(status=MeetingStatus.FAILED, error="boom")
    env.repository.save(failed)

    second = env.service.analyze_upload(data=AUDIO, filename="weekly.mp3")

    assert second.duplicate is False
    assert second.meeting.meeting_id != first.meeting.meeting_id
    assert len(env.jobs.submitted) == 2


@pytest.mark.parametrize(
    ("data", "filename", "message"),
    [
        (b"", "meeting.mp3", "empty"),
        (b"x" * 10, "meeting.txt", "Unsupported"),
        (b"x" * (1024 * 1024 + 1), "meeting.mp3", "larger"),
    ],
)
def test_upload_validation_rejects_before_creating_a_meeting(
    env: Env, data: bytes, filename: str, message: str
) -> None:
    with pytest.raises(InvalidInputError, match=message):
        env.service.analyze_upload(data=data, filename=filename)
    assert env.ingestion.calls == []
    assert env.jobs.submitted == []


def test_invalid_audio_raises_422_and_leaves_no_files(env: Env) -> None:
    env.ingestion.fail = True
    with pytest.raises(InvalidInputError, match="not valid audio"):
        env.service.analyze_upload(data=AUDIO, filename="weekly.mp3")
    assert list(Path(env.settings.recordings_dir).glob("*")) == []


def test_storage_failure_cleans_up_and_fails_the_upload(tmp_path: Path) -> None:
    storage = FakeStorage()
    storage.fail_upload = True
    env = Env(tmp_path, storage=storage)

    with pytest.raises(DependencyUnavailableError, match="could not be stored"):
        env.service.analyze_upload(data=AUDIO, filename="weekly.mp3")

    assert env.repository.list_meetings()[1] == 0
    assert list(Path(env.settings.recordings_dir).glob("*")) == []
    assert env.jobs.submitted == []


def test_queue_failure_is_reported_and_recorded(env: Env) -> None:
    env.jobs.fail = True

    with pytest.raises(DependencyUnavailableError, match="queue is unavailable"):
        env.service.analyze_upload(data=AUDIO, filename="weekly.mp3")

    records, total = env.repository.list_meetings()
    assert total == 1
    assert records[0].status is MeetingStatus.FAILED
    assert "redis is down" in (records[0].error or "")


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------


def test_list_supports_search_filter_sort_and_pagination(env: Env) -> None:
    env.repository.save(make_record("a", filename="alpha.mp3", created_at=NOW))
    env.repository.save(
        make_record(
            "b",
            filename="beta.mp3",
            created_at=NOW + timedelta(minutes=1),
            status=MeetingStatus.COMPLETED,
        )
    )
    env.repository.save(
        make_record(
            "c",
            filename="beta-alpha.mp3",
            created_at=NOW + timedelta(minutes=2),
            status=MeetingStatus.COMPLETED,
        )
    )

    page = env.service.list_meetings(search="alpha", sort="filename", order="asc", limit=1)
    assert page.total == 2
    assert [item.meeting_id for item in page.items] == ["a"]
    assert page.has_more is True

    completed = env.service.list_meetings(statuses=[MeetingStatus.COMPLETED])
    assert completed.total == 2
    assert {item.meeting_id for item in completed.items} == {"b", "c"}

    newest = env.service.list_meetings(sort="created_at", order="desc")
    assert [item.meeting_id for item in newest.items] == ["c", "b", "a"]


def test_status_reports_progress(env: Env) -> None:
    record = make_record(status=MeetingStatus.PROCESSING, stage=ProcessingStage.ASR)
    env.repository.save(record.advance(progress=35, attempts=1))

    status = env.service.status("m1")
    assert status.status is MeetingStatus.PROCESSING
    assert status.stage is ProcessingStage.ASR
    assert status.progress == 35
    assert status.attempts == 1


def test_detail_composes_transcript_speakers_sentiment_and_minutes(env: Env) -> None:
    record = make_record(status=MeetingStatus.COMPLETED, stage=ProcessingStage.DONE)
    env.repository.save(
        record.advance(
            progress=100,
            metrics={"counts": {"speaker_count": 1, "decision_count": 1}},
        )
    )
    env.analysis.save(
        "m1",
        {
            "segments": [
                {
                    "segment_id": "0",
                    "start_time": 0.0,
                    "end_time": 5.0,
                    "text": "WE AGREED TO USE THE NEW TEMPLATE",
                    "speaker_id": "S1",
                    "speaker_label": "Speaker 1",
                    "confidence": 0.9,
                    "intent_label": "KEY_DECISION",
                    "intent_confidence": 0.9,
                    "sentiment": "positive",
                }
            ],
            "speakers": [
                {
                    "speaker_id": "S1",
                    "speaker_name": "Speaker 1",
                    "segment_count": 1,
                    "speaking_time_s": 5.0,
                    "share_percent": 100.0,
                }
            ],
            "sentiment": {
                "timeline": [
                    {
                        "start_ms": 0,
                        "end_ms": 5000,
                        "speaker_id": "S1",
                        "sentiment": "positive",
                        "confidence": 0.9,
                    }
                ],
                "model_version": "fake",
            },
        },
    )
    mom = MomService(
        config=MomConfig(),
        repository=env.minutes,
    )
    mom.generate_and_save(
        MomInput(
            segments=(
                MomSegment(
                    segment_id="0",
                    text="WE AGREED TO USE THE NEW TEMPLATE",
                    speaker="Speaker 1",
                    start_time=0.0,
                    end_time=5.0,
                    intent_label=IntentLabel.KEY_DECISION,
                ),
            ),
            meeting_id="m1",
        )
    )

    detail = env.service.detail("m1")

    assert detail.meeting.meeting_id == "m1"
    assert detail.metrics.counts["decision_count"] == 1
    assert detail.transcript[0].intent_label == "KEY_DECISION"
    assert detail.transcript[0].sentiment == "positive"
    assert detail.speakers[0].speaking_time_s == 5.0
    assert detail.sentiment.counts == {"positive": 1}
    assert detail.sentiment.model_version == "fake"
    assert detail.decisions[0].decision == "WE AGREED TO USE THE NEW TEMPLATE"
    assert detail.summary is not None
    assert detail.overview is not None


def test_detail_without_processing_returns_empty_sections(env: Env) -> None:
    env.repository.save(make_record())

    detail = env.service.detail("m1")
    assert detail.transcript == []
    assert detail.decisions == []
    assert detail.summary is None


def test_get_missing_meeting_raises_not_found(env: Env) -> None:
    with pytest.raises(NotFoundError):
        env.service.get_meeting("missing")
    with pytest.raises(NotFoundError):
        env.service.get_meeting("../escape")


# ---------------------------------------------------------------------------
# Deletion
# ---------------------------------------------------------------------------


def test_delete_removes_record_audio_and_minutes(tmp_path: Path) -> None:
    storage = FakeStorage()
    env = Env(tmp_path, storage=storage)
    record = make_record(status=MeetingStatus.COMPLETED).advance(
        audio_object_key="m1/original.mp3"
    )
    env.repository.save(record)
    recording_dir = Path(env.settings.recordings_dir) / "m1"
    (recording_dir / "processed").mkdir(parents=True)
    (recording_dir / "processed" / "audio.wav").write_bytes(b"wav")
    env.analysis.save("m1", {"segments": []})
    env.minutes.save("m1", {"schema_version": 1, "meeting_id": "m1"})

    env.service.delete("m1")

    assert env.repository.get("m1") is None
    assert not recording_dir.exists()
    assert storage.deleted == ["m1/original.mp3"]
    assert env.minutes.get("m1") is None


def test_delete_is_refused_while_processing(env: Env) -> None:
    env.repository.save(make_record(status=MeetingStatus.PROCESSING))
    with pytest.raises(ConflictError):
        env.service.delete("m1")


def test_delete_keeps_the_meeting_when_storage_deletion_fails(tmp_path: Path) -> None:
    storage = FakeStorage()
    storage.fail_delete = True
    env = Env(tmp_path, storage=storage)
    env.repository.save(
        make_record(status=MeetingStatus.COMPLETED).advance(
            audio_object_key="m1/original.mp3"
        )
    )

    with pytest.raises(DependencyUnavailableError):
        env.service.delete("m1")
    assert env.repository.get("m1") is not None
