"""Tests for the Minutes-of-Meeting module.

The transcript fixtures are synthetic but shaped like real output: a decision
agreement, a first-person assignment with a deadline, an ownerless request, an
open question, a blocker, general discussion (including a duplicate), and a
hedged suggestion that must stay out of the commitments.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from app.core.config import Settings
from app.domain.alignment import (
    ATTRIBUTION_SEGMENT,
    AlignedSegment,
    AlignedTranscript,
    AlignmentMetrics,
    AlignmentOptions,
    OverlapInfo,
)
from app.domain.intent import IntentLabel
from app.domain.mom import IntentAnnotation, MomConfig, MomInput, MomSegment, build_mom_input
from app.repositories.minutes import (
    LocalMinutesRepository,
    MinutesPersistenceError,
    SavedMinutes,
    SupabaseMinutesRepository,
    resolve_minutes_repository,
)
from app.schemas.mom import ActionItem, MinutesOfMeeting, validate_minutes
from app.services.mom import MomService, MomValidationError
from pydantic import ValidationError

CLOCK = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)

# (speaker, text, start, end)
TRANSCRIPT = [
    ("Speaker 1", "WE AGREED TO USE THE NEW TEMPLATE FOR ALL DOCUMENTS", 0.0, 8.0),
    ("Speaker 1", "WE ALSO DECIDED TO MOVE THE RELEASE TO MARCH", 8.0, 16.0),
    ("Speaker 2", "I'LL PREPARE THE REVISED PROPOSAL BY FRIDAY", 16.0, 24.0),
    ("Speaker 2", "PLEASE UPDATE THE DOCUMENTATION WITH THESE CHANGES", 24.0, 32.0),
    ("Speaker 3", "CAN WE GET THE BUDGET NUMBERS FROM FINANCE", 32.0, 40.0),
    ("Speaker 3", "THE EXPORT IS NOT GOING TO FIT THE REQUIREMENTS", 40.0, 50.0),
    (
        "Speaker 1",
        "WE'RE NOT GOING TO SHIP THE EXPORT UNTIL THE REQUIREMENTS ARE CONFIRMED",
        50.0,
        62.0,
    ),
    ("Speaker 2", "THE DATABASE MIGRATION IS BLOCKED", 62.0, 70.0),
    ("Speaker 2", "THE WEATHER HAS BEEN TERRIBLE THIS WEEK", 70.0, 78.0),
    ("Speaker 3", "I THINK THE REMOTE LOOKS REALLY NICE", 78.0, 86.0),
    ("Speaker 1", "MAYBE WE COULD ADD A DARK MODE TO THE APP", 86.0, 96.0),
    ("Speaker 2", "THE WEATHER HAS BEEN TERRIBLE THIS WEEK", 96.0, 104.0),
    ("Speaker 3", "I'LL SEND THE REPORT TOMORROW", 104.0, 112.0),
]

LABELS = {
    "0": IntentLabel.KEY_DECISION,
    "1": IntentLabel.KEY_DECISION,
    "2": IntentLabel.ACTION_ITEM,
    "3": IntentLabel.ACTION_ITEM,
    "4": IntentLabel.QUESTION_BLOCKER,
    "5": IntentLabel.QUESTION_BLOCKER,
    "6": IntentLabel.KEY_DECISION,
    "7": IntentLabel.QUESTION_BLOCKER,
    "8": IntentLabel.GENERAL_DISCUSSION,
    "9": IntentLabel.GENERAL_DISCUSSION,
    "10": IntentLabel.GENERAL_DISCUSSION,
    "11": IntentLabel.GENERAL_DISCUSSION,
    "12": IntentLabel.ACTION_ITEM,
}

CONFIDENCES = {"2": 0.91, "3": 0.77, "12": 0.88}

SENTIMENTS = {"0": "positive", "3": "neutral", "5": "negative", "7": "negative", "8": "neutral"}


def aligned_transcript(
    rows: list[tuple[str, str, float, float]],
) -> AlignedTranscript:
    segments = tuple(
        AlignedSegment(
            start_time=start,
            end_time=end,
            text=text,
            speaker_id=f"S{speaker[-1]}",
            speaker_label=speaker,
            confidence=0.9,
            attribution=ATTRIBUTION_SEGMENT,
            unassigned_reason=None,
            asr_confidence=0.9,
            overlap=OverlapInfo(has_overlap=False, speaker_ids=(), overlap_time_s=0.0),
            segment_id=index,
        )
        for index, (speaker, text, start, end) in enumerate(rows)
    )
    metrics = AlignmentMetrics(
        alignment_time_s=0.01,
        segment_count=len(segments),
        aligned_segment_count=len(segments),
        unassigned_segment_count=0,
        ambiguous_segment_count=0,
        unknown_segment_count=0,
        word_count=sum(len(text.split()) for _, text, _, _ in rows),
        speaker_count=len({speaker for speaker, *_ in rows}),
        interval_count=len(segments),
    )
    return AlignedTranscript(
        segments=segments,
        speakers=(),
        metrics=metrics,
        options=AlignmentOptions(),
        recording_id="rec-1",
    )


def mom_input() -> MomInput:
    intents = {
        segment_id: IntentAnnotation(
            segment_id=segment_id,
            label=label,
            confidence=CONFIDENCES.get(segment_id),
        )
        for segment_id, label in LABELS.items()
    }
    return build_mom_input(
        aligned_transcript(TRANSCRIPT), intents=intents, sentiments=SENTIMENTS
    )


def service(
    *,
    config: MomConfig | None = None,
    summarizer=None,
    repository=None,
) -> MomService:
    return MomService(
        config=config,
        summarizer=summarizer,
        repository=repository,
        clock=lambda: CLOCK,
    )


def general_discussion_input() -> MomInput:
    rows = [
        ("Speaker 1", "THE WEATHER HAS BEEN TERRIBLE THIS WEEK", 0.0, 5.0),
        ("Speaker 2", "I WATCHED A MOVIE LAST NIGHT", 5.0, 10.0),
    ]
    intents = {
        str(index): IntentAnnotation(str(index), IntentLabel.GENERAL_DISCUSSION)
        for index in range(len(rows))
    }
    return build_mom_input(aligned_transcript(rows), intents=intents)


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------


def test_action_items_carry_task_owner_deadline_and_source() -> None:
    mom = service().generate(mom_input())

    first = mom.action_items[0]
    assert first.task == "I'LL PREPARE THE REVISED PROPOSAL BY FRIDAY"
    assert first.owner == "Speaker 2"
    assert first.deadline == "BY FRIDAY"
    assert first.source_segment_ids == ["2"]
    assert first.confidence == 0.91
    assert first.status == "pending"


def test_owner_and_deadline_stay_null_when_not_stated() -> None:
    mom = service().generate(mom_input())

    request = next(item for item in mom.action_items if item.task.startswith("PLEASE"))
    assert request.owner is None
    assert request.deadline is None
    assert request.source_segment_ids == ["3"]

    report = next(item for item in mom.action_items if "SEND THE REPORT" in item.task)
    assert report.owner == "Speaker 3"
    assert report.deadline == "TOMORROW"


def test_decisions_are_quoted_with_speaker_and_segments() -> None:
    mom = service().generate(mom_input())

    assert [item.source_segment_ids for item in mom.decisions] == [["0"], ["1"], ["6"]]
    assert mom.decisions[0].decision == "WE AGREED TO USE THE NEW TEMPLATE FOR ALL DOCUMENTS"
    assert mom.decisions[0].speaker == "Speaker 1"


def test_questions_and_blockers_are_split_by_form() -> None:
    mom = service().generate(mom_input())

    kinds = {item.kind for item in mom.questions}
    assert kinds == {"question", "blocker"}
    by_id = {item.source_segment_ids[0]: item for item in mom.questions}
    assert by_id["4"].kind == "question"
    assert by_id["5"].kind == "blocker"
    assert by_id["7"].kind == "blocker"


def test_unresolved_issues_exclude_blockers_answered_by_a_decision() -> None:
    mom = service().generate(mom_input())

    # Segment 5 (export vs requirements) is followed by a decision touching the
    # same content and is therefore considered addressed; 4 and 7 are not.
    assert [issue.source_segment_ids for issue in mom.unresolved_issues] == [["4"], ["7"]]
    assert mom.overview.question_count == 3
    assert mom.overview.unresolved_issue_count == 2


def test_discussion_points_are_verbatim_deduplicated_and_capped() -> None:
    mom = service().generate(mom_input())

    points = [point.point for point in mom.discussion_points]
    assert "THE WEATHER HAS BEEN TERRIBLE THIS WEEK" in points
    assert points.count("THE WEATHER HAS BEEN TERRIBLE THIS WEEK") == 1
    assert all(point.source_segment_ids for point in mom.discussion_points)
    assert mom.discussion_points[0].sentiment == "neutral"


def test_follow_ups_are_separate_from_committed_action_items() -> None:
    mom = service().generate(mom_input())

    assert len(mom.follow_up_recommendations) == 1
    follow_up = mom.follow_up_recommendations[0]
    assert follow_up.recommendation == "MAYBE WE COULD ADD A DARK MODE TO THE APP"
    assert follow_up.kind == "suggestion"
    assert follow_up.source_segment_ids == ["10"]
    assert follow_up.confidence is None
    assert follow_up.recommendation not in {item.task for item in mom.action_items}


def test_overview_reports_factual_metadata() -> None:
    mom = service().generate(mom_input())

    overview = mom.overview
    assert overview.meeting_id == "rec-1"
    assert overview.title is None
    assert overview.participant_count == 3
    assert overview.participants == ["Speaker 1", "Speaker 2", "Speaker 3"]
    assert overview.segment_count == 13
    assert overview.duration_seconds == 112.0
    assert overview.decision_count == 3
    assert overview.action_item_count == 3
    assert overview.sentiment is not None
    assert overview.sentiment.analysed_segments == 5
    assert overview.sentiment.negative == 2


def test_summary_is_extractive_and_grounded_by_default() -> None:
    mom = service().generate(mom_input())

    assert mom.executive_summary.method == "extractive"
    assert mom.coverage.abstractive_used is False
    assert "13 transcript segments" in mom.executive_summary.text
    assert "3 decision(s), 3 action item(s) and 3 question(s)/blocker(s)" in (
        mom.executive_summary.text
    )
    assert mom.executive_summary.source_segment_ids


def test_general_discussion_alone_never_invents_commitments() -> None:
    mom = service().generate(general_discussion_input())

    assert mom.decisions == []
    assert mom.action_items == []
    assert mom.questions == []
    assert mom.unresolved_issues == []
    assert mom.follow_up_recommendations == []
    assert mom.executive_summary.text
    assert mom.overview.decision_count == 0


def test_every_reference_resolves_to_an_input_segment() -> None:
    mom = service().generate(mom_input())
    known = {segment.segment_id for segment in mom_input().segments}

    referenced = set(mom.executive_summary.source_segment_ids)
    for section in (
        mom.discussion_points,
        mom.decisions,
        mom.action_items,
        mom.questions,
        mom.unresolved_issues,
        mom.follow_up_recommendations,
    ):
        for item in section:
            referenced.update(item.source_segment_ids)
    assert referenced <= known


# ---------------------------------------------------------------------------
# Long transcripts
# ---------------------------------------------------------------------------


def long_discussion_input(count: int = 60) -> MomInput:
    segments = tuple(
        MomSegment(
            segment_id=f"s{index}",
            text=f"SEGMENT {index} DISCUSSES TOPIC {index} AND DETAIL {index}",
            speaker=f"Speaker {index % 3 + 1}",
            start_time=float(index),
            end_time=float(index) + 1.0,
            intent_label=IntentLabel.GENERAL_DISCUSSION,
        )
        for index in range(count)
    )
    return MomInput(segments=segments, meeting_id="long-meeting")


def test_long_transcript_is_chunked_and_selection_is_deterministic() -> None:
    config = MomConfig(max_chunk_chars=400, max_discussion_points=6)
    mom = service(config=config).generate(long_discussion_input())

    assert mom.coverage.chunk_count > 1
    assert 0 < len(mom.discussion_points) <= 6
    assert len(mom.discussion_points) == len(
        {point.source_segment_ids[0] for point in mom.discussion_points}
    )

    again = service(config=config).generate(long_discussion_input())
    assert again.model_dump() == mom.model_dump()


# ---------------------------------------------------------------------------
# Abstractive summarisation
# ---------------------------------------------------------------------------


class _FixedSummarizer:
    def __init__(self, text: str) -> None:
        self.text = text
        self.prompts: list[str] = []

    def summarize(self, prompt: str, *, max_chars: int) -> str:
        self.prompts.append(prompt)
        return self.text


def test_abstractive_summary_is_used_when_grounded() -> None:
    summarizer = _FixedSummarizer(
        "The team discussed the export requirements and the budget numbers."
    )
    mom = service(
        config=MomConfig(abstractive=True), summarizer=summarizer
    ).generate(mom_input())

    assert mom.executive_summary.method == "abstractive"
    assert mom.coverage.abstractive_used is True
    assert "export requirements" in mom.executive_summary.text
    assert "Use only facts" in summarizer.prompts[0]


def test_ungrounded_abstractive_summary_falls_back_to_extractive() -> None:
    summarizer = _FixedSummarizer("Sarah will approve the budget by Monday.")
    mom = service(
        config=MomConfig(abstractive=True), summarizer=summarizer
    ).generate(mom_input())

    assert mom.executive_summary.method == "extractive"
    assert mom.coverage.abstractive_used is False
    assert "Sarah" not in mom.executive_summary.text
    assert "Monday" not in mom.executive_summary.text
    assert any("not in the transcript" in warning for warning in mom.warnings)


def test_failing_summarizer_falls_back_to_extractive() -> None:
    class _Broken:
        def summarize(self, prompt: str, *, max_chars: int) -> str:
            raise RuntimeError("upstream timeout")

    mom = service(config=MomConfig(abstractive=True), summarizer=_Broken()).generate(
        mom_input()
    )

    assert mom.executive_summary.method == "extractive"
    assert any("upstream timeout" in warning for warning in mom.warnings)


def test_abstractive_configuration_requires_a_summarizer() -> None:
    with pytest.raises(ValueError, match="no summarizer"):
        MomService(config=MomConfig(abstractive=True))


# ---------------------------------------------------------------------------
# Schema validation
# ---------------------------------------------------------------------------


def test_document_round_trips_through_the_schema() -> None:
    mom = service().generate(mom_input())

    validated = validate_minutes(mom.model_dump())
    assert isinstance(validated, MinutesOfMeeting)
    assert validated.model_dump() == mom.model_dump()
    # JSON-safe for Supabase/HTTP.
    assert json.loads(json.dumps(mom.model_dump(mode="json")))["schema_version"] == 1


def test_schema_rejects_impossible_or_unknown_values() -> None:
    with pytest.raises(ValidationError):
        ActionItem(task="Do it", status="done")
    with pytest.raises(ValidationError):
        ActionItem(task="Do it", confidence=1.5)
    with pytest.raises(ValidationError):
        ActionItem(task="Do it", invented_field=True)
    with pytest.raises(ValidationError):
        validate_minutes({"schema_version": 1})


def test_unknown_owner_is_rejected_by_validation() -> None:
    generator = service()
    source = mom_input()
    payload = generator.generate(source).model_dump()
    payload["action_items"][0]["owner"] = "Nobody Real"

    with pytest.raises(MomValidationError, match="not a speaker"):
        generator._validate(  # noqa: SLF001 - the guard is the unit under test
            MinutesOfMeeting.model_validate(payload), generator._units(source)  # noqa: SLF001
        )


def test_source_ids_must_exist() -> None:
    with pytest.raises(MomValidationError, match="unknown segments"):
        service()._check_quote(  # noqa: SLF001 - the guard is the unit under test
            "SOMETHING", ["missing"], {}, set(), "action item"
        )


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


class _RecordingRepository:
    def __init__(self) -> None:
        self.saved: list[tuple[str, dict]] = []

    def save(self, meeting_id: str, payload) -> SavedMinutes:
        self.saved.append((meeting_id, dict(payload)))
        return SavedMinutes(meeting_id=meeting_id, backend="fake", location="memory://mom")

    def get(self, meeting_id: str) -> dict | None:
        return None


def test_generate_and_save_persists_the_validated_document() -> None:
    repository = _RecordingRepository()
    outcome = service(repository=repository).generate_and_save(mom_input())

    assert outcome.saved.meeting_id == "rec-1"
    assert outcome.saved.backend == "fake"
    meeting_id, payload = repository.saved[0]
    assert meeting_id == "rec-1"
    assert validate_minutes(payload).meeting_id == "rec-1"
    assert payload["generated_at"] == "2026-01-01T09:00:00Z"


def test_generate_and_save_requires_meeting_id_and_repository() -> None:
    without_id = MomInput(segments=mom_input().segments, meeting_id=None)
    with pytest.raises(ValueError, match="meeting_id"):
        service(repository=_RecordingRepository()).generate_and_save(without_id)
    with pytest.raises(MinutesPersistenceError, match="no minutes repository"):
        service().generate_and_save(mom_input())


def test_local_repository_round_trip(tmp_path: Path) -> None:
    repository = LocalMinutesRepository(tmp_path)
    payload = {"schema_version": 1, "meeting_id": "rec-1"}

    saved = repository.save("rec-1", payload)

    assert saved.backend == "local"
    assert Path(saved.location).is_file()
    assert repository.get("rec-1") == payload
    assert repository.get("rec-2") is None


def test_supabase_repository_upserts_meeting_minutes() -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return httpx.Response(201, json={})

    repository = SupabaseMinutesRepository(
        supabase_url="https://project.supabase.co",
        service_role_key="service-role-key",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    payload = {
        "schema_version": 1,
        "meeting_id": "rec-1",
        "generated_at": "2026-01-01T09:00:00Z",
    }

    saved = repository.save("rec-1", payload)

    request = captured["request"]
    assert saved.backend == "supabase"
    assert saved.location == "https://project.supabase.co/rest/v1/meeting_minutes"
    assert request.method == "POST"
    assert request.url.path == "/rest/v1/meeting_minutes"
    assert request.url.params["on_conflict"] == "meeting_id"
    assert request.headers["apikey"] == "service-role-key"
    assert request.headers["Authorization"] == "Bearer service-role-key"
    assert "merge-duplicates" in request.headers["Prefer"]

    body = json.loads(request.content)
    assert body["meeting_id"] == "rec-1"
    assert body["payload"] == payload
    assert "service-role-key" not in request.content.decode("utf-8")


def test_supabase_repository_reports_http_errors() -> None:
    repository = SupabaseMinutesRepository(
        supabase_url="https://project.supabase.co",
        service_role_key="service-role-key",
        client=httpx.Client(
            transport=httpx.MockTransport(lambda request: httpx.Response(500, text="boom"))
        ),
    )
    with pytest.raises(MinutesPersistenceError, match="HTTP 500"):
        repository.save("rec-1", {"meeting_id": "rec-1"})


def test_supabase_repositories_share_one_http_client() -> None:
    settings = Settings(
        _env_file=None,
        supabase_url="https://shared.supabase.co",
        supabase_service_role_key="service-role-key",
    )

    first = resolve_minutes_repository(settings)
    second = resolve_minutes_repository(settings)

    assert isinstance(first, SupabaseMinutesRepository)
    assert isinstance(second, SupabaseMinutesRepository)
    # Reusing the client keeps the TLS connection to PostgREST alive between
    # requests; a fresh repository per request used to handshake every time.
    assert first._client is second._client


def test_resolve_repository_prefers_supabase_and_rejects_half_config(tmp_path: Path) -> None:
    local = resolve_minutes_repository(
        Settings(
            _env_file=None,
            data_dir=tmp_path,
            supabase_url=None,
            supabase_service_role_key=None,
        )
    )
    assert isinstance(local, LocalMinutesRepository)

    supabase = resolve_minutes_repository(
        Settings(
            _env_file=None,
            data_dir=tmp_path,
            supabase_url="https://project.supabase.co",
            supabase_service_role_key="service-role-key",
        )
    )
    assert isinstance(supabase, SupabaseMinutesRepository)

    with pytest.raises(MinutesPersistenceError, match="SAMCI_SUPABASE_SERVICE_ROLE_KEY"):
        resolve_minutes_repository(
            Settings(
                _env_file=None,
                data_dir=tmp_path,
                supabase_url="https://project.supabase.co",
                supabase_service_role_key=None,
            )
        )


def test_service_from_settings_uses_local_repository_without_credentials(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        supabase_url=None,
        supabase_service_role_key=None,
    )
    configured = MomService.from_settings(settings, clock=lambda: CLOCK)
    outcome = configured.generate_and_save(mom_input())

    assert outcome.saved.backend == "local"
    assert Path(outcome.saved.location).is_file()
