"""Mocked ASR tests: real transcriber/registry/repository, fake model."""

from __future__ import annotations

import json
import math

import numpy as np
import pytest
from app.domain.transcript import segment_confidence
from app.ml.asr import WhisperTranscriber
from app.ml.errors import (
    EmptyTranscriptError,
    InvalidAudioInputError,
    ModelUnavailableError,
    TranscriptionFailedError,
)
from app.ml.registry import WhisperModelRegistry
from app.repositories.transcripts import LocalTranscriptRepository

from tests.asr_fakes import (
    DEFAULT_SEGMENTS,
    FakeInfo,
    FakeModel,
    FakeSegment,
    FakeWord,
    make_settings,
    make_transcriber,
    write_wav,
)


@pytest.fixture()
def audio(tmp_path):
    return write_wav(tmp_path / "audio.wav")


def test_timestamps_and_text_are_preserved(audio):
    transcriber, fake, _, _ = make_transcriber()

    result = transcriber.transcribe(audio)

    assert [s.start_time for s in result.segments] == [0.0, 6.48]
    assert [s.end_time for s in result.segments] == [5.44, 10.0]
    assert result.segments[0].text == " Hello. This is a short test recording."
    assert result.text == "Hello. This is a short test recording. We review the quarterly budget."
    assert result.segments[0].avg_logprob == pytest.approx(-0.25)
    assert result.segments[1].avg_logprob == pytest.approx(-0.5)
    assert result.segments[0].no_speech_prob == pytest.approx(0.01)


def test_audio_is_passed_as_canonical_array(audio):
    transcriber, fake, _, _ = make_transcriber()

    transcriber.transcribe(audio)

    passed = fake.calls[0]["audio"]
    assert isinstance(passed, np.ndarray)
    assert passed.dtype.name == "float32"
    assert passed.ndim == 1
    assert 15_000 < passed.size <= 16_000  # exactly one second at 16 kHz


def test_confidence_is_derived_from_logprob(audio):
    transcriber, _, _, _ = make_transcriber()

    result = transcriber.transcribe(audio)

    assert result.segments[0].confidence == pytest.approx(round(math.exp(-0.25), 4))
    assert result.segments[1].confidence == pytest.approx(round(math.exp(-0.5), 4))
    assert segment_confidence(None) is None
    assert segment_confidence(float("nan")) is None


def test_missing_logprob_yields_none_confidence_and_no_nan_in_json(audio):
    segments = [FakeSegment(id=0, start=0.0, end=1.0, text=" Hi.", avg_logprob=None)]
    transcriber, _, _, _ = make_transcriber(model=FakeModel(segments=segments))

    result = transcriber.transcribe(audio)
    payload = result.to_dict()

    assert result.segments[0].confidence is None
    assert payload["segments"][0]["confidence"] is None
    # allow_nan=False proves no NaN/Infinity leaks into the persisted JSON.
    json.dumps(payload, allow_nan=False)


def test_words_are_mapped_when_the_model_returns_them(audio):
    segments = [FakeSegment(id=0, start=0.0, end=1.0, text=" Hello world.", words=[
        FakeWord(0.0, 0.4, " Hello", 0.9),
        FakeWord(0.45, 0.9, " world", None),
    ])]
    transcriber, fake, _, _ = make_transcriber(
        model=FakeModel(segments=segments), settings=make_settings(asr_word_timestamps=True)
    )

    result = transcriber.transcribe(audio)

    assert fake.calls[0]["word_timestamps"] is True
    words = result.segments[0].words
    assert [(w.start_time, w.end_time, w.text) for w in words] == [
        (0.0, 0.4, " Hello"),
        (0.45, 0.9, " world"),
    ]
    assert words[0].confidence == pytest.approx(0.9)
    assert words[1].confidence is None


def test_language_detection_and_alternatives(audio):
    transcriber, _, _, _ = make_transcriber()

    result = transcriber.transcribe(audio)

    assert result.language.language == "en"
    assert result.language.probability == pytest.approx(0.98)
    assert result.language.requested_language is None
    assert [code for code, _ in result.language.alternatives] == ["en", "de", "fr"]


def test_explicit_language_is_forwarded(audio):
    transcriber, fake, _, _ = make_transcriber()

    result = transcriber.transcribe(audio, language="de")

    assert fake.calls[0]["language"] == "de"
    assert result.language.requested_language == "de"


def test_progress_is_reported_and_monotonic(audio):
    events = []
    transcriber, _, _, _ = make_transcriber(
        model=FakeModel(segments=DEFAULT_SEGMENTS, info=FakeInfo(duration=10.0))
    )

    transcriber.transcribe(audio, progress=events.append)

    assert [event.segment_count for event in events] == [1, 2]
    assert [event.processed_s for event in events] == [5.44, 10.0]
    ratios = [event.ratio for event in events]
    assert ratios == sorted(ratios)
    assert ratios[-1] == pytest.approx(1.0)


def test_empty_transcript_raises(audio):
    transcriber, _, _, _ = make_transcriber(model=FakeModel(segments=[]))

    with pytest.raises(EmptyTranscriptError, match="no transcript segments"):
        transcriber.transcribe(audio)


def test_inference_failure_is_wrapped(audio):
    transcriber, _, _, _ = make_transcriber(
        model=FakeModel(error=RuntimeError("decode exploded"))
    )

    with pytest.raises(TranscriptionFailedError, match="decode exploded"):
        transcriber.transcribe(audio)


def test_non_16k_audio_is_rejected(tmp_path):
    path = write_wav(tmp_path / "cd.wav", sample_rate=44_100, channels=2)
    transcriber, fake, _, _ = make_transcriber()

    with pytest.raises(InvalidAudioInputError, match="16000 Hz"):
        transcriber.transcribe(path)

    assert fake.calls == []  # rejected before inference


def test_stereo_audio_is_rejected(tmp_path):
    path = write_wav(tmp_path / "stereo.wav", channels=2)
    transcriber, _, _, _ = make_transcriber()

    with pytest.raises(InvalidAudioInputError, match="mono"):
        transcriber.transcribe(path)


def test_missing_audio_is_rejected(tmp_path):
    transcriber, _, _, _ = make_transcriber()

    with pytest.raises(InvalidAudioInputError, match="does not exist"):
        transcriber.transcribe(tmp_path / "nope.wav")


def test_model_is_not_loaded_until_transcription(audio):
    transcriber, _, specs, registry = make_transcriber()

    assert specs == []
    assert registry.is_loaded is False

    transcriber.transcribe(audio)

    assert len(specs) == 1
    assert registry.is_loaded is True
    assert registry.loaded_spec.model == "base"


def test_model_is_cached_between_transcriptions(audio):
    transcriber, fake, specs, registry = make_transcriber()

    transcriber.transcribe(audio)
    transcriber.transcribe(audio)

    assert len(specs) == 1
    assert registry.load_count == 1
    assert len(fake.calls) == 2


def test_model_load_failure_is_actionable(monkeypatch, audio):
    settings = make_settings()

    def broken_factory(spec):
        raise OSError("connection refused")

    registry = WhisperModelRegistry(settings, model_factory=broken_factory)
    transcriber = WhisperTranscriber(settings, registry=registry)

    with pytest.raises(ModelUnavailableError, match="SAMCI_ASR_LOCAL_FILES_ONLY"):
        transcriber.transcribe(audio)


def test_cuda_library_failure_falls_back_to_cpu(monkeypatch, audio):
    monkeypatch.setattr("app.ml.registry.cuda_device_count", lambda: 1)
    settings = make_settings(asr_device="auto")

    created = {}

    def factory(spec):
        if spec.device == "cuda":
            created["cuda"] = FakeModel(
                error=RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
            )
            return created["cuda"]
        created["cpu"] = FakeModel()
        return created["cpu"]

    registry = WhisperModelRegistry(settings, model_factory=factory)
    transcriber = WhisperTranscriber(settings, registry=registry)

    result = transcriber.transcribe(audio)

    assert result.model.device == "cpu"
    assert result.model.compute_type == "int8"
    assert any("cublas64_12" in warning for warning in result.warnings)
    assert any("fell back to CPU" in warning for warning in result.warnings)


def test_strict_cuda_does_not_fall_back(audio):
    transcriber, _, _, _ = make_transcriber(
        settings=make_settings(asr_device="cuda"),
        model=FakeModel(error=RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")),
    )

    with pytest.raises(TranscriptionFailedError, match="cublas64_12"):
        transcriber.transcribe(audio)


def test_result_serialises_through_the_repository(tmp_path, audio):
    repository = LocalTranscriptRepository(tmp_path / "recordings")
    transcriber, _, _, _ = make_transcriber()

    result = transcriber.transcribe(audio)
    path = repository.save("abc123", result.to_dict())
    reloaded = repository.get("abc123")

    assert path.name == "transcription.json"
    assert path.parent.name == "abc123"
    assert reloaded is not None
    assert reloaded["schema_version"] == result.schema_version == 1
    assert reloaded["segments"][0]["start_time"] == 0.0
    assert reloaded["segments"][0]["text"].strip() == "Hello. This is a short test recording."
    assert reloaded["metrics"]["segment_count"] == 2
    assert reloaded["language"]["language"] == "en"
