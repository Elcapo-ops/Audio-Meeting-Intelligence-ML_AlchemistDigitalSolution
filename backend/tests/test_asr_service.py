"""Repository and service tests for the transcription module."""

from __future__ import annotations

import json

import pytest
from app.ml.errors import InvalidAudioInputError
from app.repositories.transcripts import LocalTranscriptRepository
from app.services.transcription import TranscriptionService

from tests.asr_fakes import make_settings, make_transcriber, write_wav


def test_repository_round_trip(tmp_path):
    repository = LocalTranscriptRepository(tmp_path)
    payload = {"schema_version": 1, "segments": [{"start_time": 0.0, "text": " Hi."}]}

    path = repository.save("rec1", payload)

    assert path == tmp_path / "rec1" / "transcription.json"
    assert repository.get("rec1") == payload
    assert not list(path.parent.glob("*.part"))  # atomic replace cleaned up


def test_repository_missing_returns_none(tmp_path):
    assert LocalTranscriptRepository(tmp_path).get("missing") is None


def test_repository_rejects_path_traversal(tmp_path):
    repository = LocalTranscriptRepository(tmp_path)
    with pytest.raises(ValueError):
        repository.get("../escape")


def test_service_requires_preprocessed_audio(tmp_path):
    settings = make_settings(data_dir=tmp_path)
    service = TranscriptionService(settings)

    with pytest.raises(InvalidAudioInputError, match="preprocessed audio"):
        service.transcribe_recording("rec1")


def test_service_transcribes_and_persists(tmp_path, monkeypatch):
    settings = make_settings(data_dir=tmp_path)
    audio_path = tmp_path / "recordings" / "rec1" / "processed" / "audio.wav"
    audio_path.parent.mkdir(parents=True)
    write_wav(audio_path)

    transcriber, _, _, _ = make_transcriber(settings=settings)
    service = TranscriptionService(settings, transcriber=transcriber)

    outcome = service.transcribe_recording("rec1", language="en")

    assert outcome.recording_id == "rec1"
    assert outcome.transcription_path == tmp_path / "recordings" / "rec1" / "transcription.json"
    assert outcome.result.language.requested_language == "en"
    stored = json.loads(outcome.transcription_path.read_text(encoding="utf-8"))
    assert stored["segments"][0]["text"].strip()
    assert stored["metrics"]["inference_time_s"] > 0
    assert stored["schema_version"] == 1


def test_service_forwards_progress(tmp_path):
    settings = make_settings(data_dir=tmp_path)
    audio_path = tmp_path / "recordings" / "rec2" / "processed" / "audio.wav"
    audio_path.parent.mkdir(parents=True)
    write_wav(audio_path)
    transcriber, _, _, _ = make_transcriber(settings=settings)
    service = TranscriptionService(settings, transcriber=transcriber)
    events = []

    service.transcribe_recording("rec2", progress=events.append)

    assert events
    # The fake reports a 12 s audio; the last segment ends at 10 s.
    assert events[-1].ratio == pytest.approx(10.0 / 12.0, abs=0.01)
