"""Alignment persistence (repository + service) and the align CLI."""

from __future__ import annotations

import json

import pytest

from app.cli import align as align_cli
from app.core.config import Settings
from app.domain.speakers import SpeakerInterval
from app.domain.transcript import TranscriptSegment
from app.repositories.alignments import LocalAlignmentRepository
from app.repositories.transcripts import LocalTranscriptRepository
from app.services.alignment import AlignmentService


def segment(start: float, end: float, text: str) -> TranscriptSegment:
    return TranscriptSegment(
        start_time=start, end_time=end, text=text, confidence=0.7, language="en"
    )


def test_repository_round_trip(tmp_path):
    repository = LocalAlignmentRepository(tmp_path)
    payload = {"schema_version": 1, "segments": [{"start_time": 0.0, "text": " Hi."}]}

    path = repository.save("rec1", payload)

    assert path == tmp_path / "rec1" / "aligned_transcript.json"
    assert repository.get("rec1") == payload
    assert not list(path.parent.glob("*.part"))


def test_repository_missing_and_traversal(tmp_path):
    repository = LocalAlignmentRepository(tmp_path)

    assert repository.get("missing") is None
    with pytest.raises(ValueError):
        repository.get("../escape")


def test_service_persists_aligned_transcript(tmp_path):
    repository = LocalAlignmentRepository(tmp_path)
    service = AlignmentService(repository=repository)

    outcome = service.align_recording(
        "rec1",
        [segment(0.0, 2.0, " We should complete the project next week.")],
        [SpeakerInterval(start_time=0.0, end_time=2.0, speaker="SPEAKER_00")],
    )

    stored = json.loads(outcome.alignment_path.read_text(encoding="utf-8"))
    assert outcome.alignment_path == tmp_path / "rec1" / "aligned_transcript.json"
    assert stored["recording_id"] == "rec1"
    assert stored["schema_version"] == 1
    assert stored["segments"][0]["text"] == " We should complete the project next week."
    assert stored["segments"][0]["speaker_id"] == "speaker_1"
    assert stored["segments"][0]["speaker_label"] == "Speaker 1"
    assert stored["segments"][0]["asr_confidence"] == 0.7
    assert stored["speakers"][0]["speaker_id"] == "speaker_1"
    assert outcome.transcript.recording_id == "rec1"


def test_align_recording_requires_a_repository():
    with pytest.raises(RuntimeError, match="repository"):
        AlignmentService().align_recording("rec1", [], [])


def test_persisted_payload_is_strict_json(tmp_path):
    repository = LocalAlignmentRepository(tmp_path)
    transcript = AlignmentService().align(
        [segment(0.0, 1.0, " Hi.")],
        [SpeakerInterval(start_time=0.0, end_time=1.0, speaker=None)],
    )

    path = repository.save("rec1", transcript.to_dict())

    # allow_nan=False inside the repository proves no NaN/Infinity is written.
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["segments"][0]["confidence"] is None
    assert payload["segments"][0]["unassigned_reason"] == "unknown_speaker"


def test_cli_aligns_files_and_prints_json(tmp_path, capsys):
    transcription = tmp_path / "transcription.json"
    transcription.write_text(
        json.dumps(
            {
                "segments": [
                    {
                        "start_time": 0.0,
                        "end_time": 2.0,
                        "text": " Hello there.",
                        "confidence": 0.9,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    intervals = tmp_path / "turns.json"
    intervals.write_text(
        json.dumps(
            [{"speaker": "SPEAKER_00", "start": 0.0, "end": 2.0}]
        ),
        encoding="utf-8",
    )

    exit_code = align_cli.main(
        ["--transcription", str(transcription), "--intervals", str(intervals)]
    )

    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["segments"][0]["speaker_id"] == "speaker_1"
    assert payload["segments"][0]["text"] == " Hello there."


def test_cli_persists_when_given_a_recording_id(tmp_path, monkeypatch, capsys):
    settings = Settings(_env_file=None, app_env="test", data_dir=tmp_path)
    monkeypatch.setattr(align_cli, "get_settings", lambda: settings)

    recording_id = "rec1"
    LocalTranscriptRepository(settings.recordings_dir).save(
        recording_id,
        {
            "segments": [
                {
                    "start_time": 0.0,
                    "end_time": 1.0,
                    "text": " Hi.",
                    "confidence": None,
                }
            ]
        },
    )
    intervals = tmp_path / "turns.json"
    intervals.write_text(
        json.dumps({"turns": [{"speaker": "A", "start": 0.0, "end": 1.0}]}),
        encoding="utf-8",
    )

    exit_code = align_cli.main(
        ["--recording-id", recording_id, "--intervals", str(intervals)]
    )

    assert exit_code == 0
    capsys.readouterr()
    path = settings.recordings_dir / recording_id / "aligned_transcript.json"
    assert path.is_file()
    assert json.loads(path.read_text(encoding="utf-8"))["segments"][0]["speaker_id"] == (
        "speaker_1"
    )


def test_cli_reports_missing_transcription(tmp_path, monkeypatch, capsys):
    settings = Settings(_env_file=None, app_env="test", data_dir=tmp_path)
    monkeypatch.setattr(align_cli, "get_settings", lambda: settings)
    intervals = tmp_path / "turns.json"
    intervals.write_text(json.dumps([]), encoding="utf-8")

    exit_code = align_cli.main(["--recording-id", "nope", "--intervals", str(intervals)])

    assert exit_code == 2
    assert "No transcription" in capsys.readouterr().err
