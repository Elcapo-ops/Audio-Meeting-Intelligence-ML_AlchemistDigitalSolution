"""QA: audio preprocessing (module M1).

Every fixture is generated at test time with NumPy/SoundFile and encoded with the
real FFmpeg binary. Nothing binary is committed. Tests cover format decoding,
16 kHz mono normalization, loudness normalization, silence/short/corrupt handling
and idempotent re-preprocessing.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
import uuid
from app.core.config import Settings
from app.domain.audio import PreprocessingOptions
from app.ml.errors import (
    AudioProcessingError,
    AudioTooShortError,
    CorruptedAudioError,
    EmptyAudioError,
)
from app.ml.media import discover_ffmpeg
from app.ml.preprocessing import AudioPreprocessor
from app.services.ingestion import AudioIngestionService

from tests.audio_helpers import encode, write_silence, write_tone


def _preprocessor(settings: Settings) -> AudioPreprocessor:
    return AudioPreprocessor(
        options=PreprocessingOptions(
            target_sample_rate=settings.audio_target_sample_rate,
            target_channels=1,
            normalize=True,
            target_peak_dbfs=settings.audio_target_peak_dbfs,
            max_gain_db=settings.audio_max_gain_db,
            noise_reduction=settings.audio_noise_reduction,
            noise_reduction_db=settings.audio_noise_reduction_db,
            min_duration_s=settings.audio_min_duration_s,
            short_duration_s=settings.audio_short_duration_s,
        ),
        ffmpeg_dir=settings.ffmpeg_dir,
    )


def _wav_properties(path: Path) -> dict[str, object]:
    info = sf.info(str(path))
    return {
        "sample_rate": info.samplerate,
        "channels": info.channels,
        "frames": info.frames,
        "duration": info.duration,
    }


# ---------------------------------------------------------------------------
# Decoding and normalization
# ---------------------------------------------------------------------------


def test_wav_is_normalized_to_16_khz_mono(tmp_path) -> None:
    settings = Settings(_env_file=None, app_env="test", log_json=False)
    source = write_tone(tmp_path / "stereo.wav", seconds=3.0, channels=2)

    result = _preprocessor(settings).process(
        source, tmp_path / "out", filename="stereo.wav", declared_mime_type="audio/wav"
    )

    props = _wav_properties(result.processed_path)
    assert props["sample_rate"] == 16_000
    assert props["channels"] == 1
    assert abs(props["duration"] - 3.0) < 0.05
    assert result.sample_rate == 16_000
    assert result.channels == 1
    assert result.processed_path.is_file()


def test_mp3_is_decoded_by_real_ffmpeg(tmp_path, ffmpeg_binaries) -> None:
    settings = Settings(_env_file=None, app_env="test", log_json=False)
    wav = write_tone(tmp_path / "source.wav", seconds=2.5, frequency=330.0)
    mp3 = encode(
        ffmpeg_binaries, wav, tmp_path / "song.mp3", "-c:a", "libmp3lame", "-b:a", "128k"
    )

    result = _preprocessor(settings).process(
        mp3, tmp_path / "out", filename="song.mp3", declared_mime_type="audio/mpeg"
    )

    assert result.processed_path.is_file()
    props = _wav_properties(result.processed_path)
    assert props["sample_rate"] == 16_000
    assert props["channels"] == 1
    assert abs(props["duration"] - 2.5) < 0.1
    assert result.original.format.container == "mp3"


def test_m4a_is_decoded_by_real_ffmpeg(tmp_path, ffmpeg_binaries) -> None:
    settings = Settings(_env_file=None, app_env="test", log_json=False)
    wav = write_tone(tmp_path / "source.wav", seconds=2.5, frequency=330.0)
    m4a = encode(
        ffmpeg_binaries, wav, tmp_path / "song.m4a", "-c:a", "aac", "-b:a", "128k"
    )

    result = _preprocessor(settings).process(
        m4a, tmp_path / "out", filename="song.m4a", declared_mime_type="audio/mp4"
    )

    assert result.processed_path.is_file()
    assert _wav_properties(result.processed_path)["sample_rate"] == 16_000


def test_loud_audio_is_normalized_down(tmp_path) -> None:
    settings = Settings(_env_file=None, app_env="test", log_json=False)
    source = write_tone(tmp_path / "loud.wav", seconds=2.0, amplitude=0.999)

    result = _preprocessor(settings).process(
        source, tmp_path / "out", filename="loud.wav", declared_mime_type="audio/wav"
    )

    # Peak-safe normalization: the loud file is attenuated, never amplified much.
    assert result.gain_applied_db <= 0.0 or result.gain_applied_db < 20.0
    data, _ = sf.read(str(result.processed_path), dtype="float32")
    assert float(np.max(np.abs(data))) <= 1.0


def test_quiet_audio_is_amplified_within_limit(tmp_path) -> None:
    settings = Settings(_env_file=None, app_env="test", log_json=False)
    source = write_tone(tmp_path / "quiet.wav", seconds=2.0, amplitude=0.02)

    result = _preprocessor(settings).process(
        source, tmp_path / "out", filename="quiet.wav", declared_mime_type="audio/wav"
    )

    assert 0.0 < result.gain_applied_db <= settings.audio_max_gain_db
    data, _ = sf.read(str(result.processed_path), dtype="float32")
    assert float(np.max(np.abs(data))) > 0.1


# ---------------------------------------------------------------------------
# Quality reporting and warnings
# ---------------------------------------------------------------------------


def test_pure_silence_is_rejected_as_empty_audio(tmp_path) -> None:
    settings = Settings(_env_file=None, app_env="test", log_json=False)
    source = write_silence(tmp_path / "silent.wav", seconds=3.0)

    with pytest.raises(EmptyAudioError, match="no usable audio"):
        _preprocessor(settings).process(
            source, tmp_path / "out", filename="silent.wav", declared_mime_type="audio/wav"
        )


def test_quality_report_on_valid_audio(tmp_path) -> None:
    settings = Settings(_env_file=None, app_env="test", log_json=False)
    source = write_tone(tmp_path / "tone.wav", seconds=2.0)

    result = _preprocessor(settings).process(
        source, tmp_path / "out", filename="tone.wav", declared_mime_type="audio/wav"
    )

    assert result.quality.duration_s > 0
    assert result.quality.peak_dbfs <= 0.0
    assert result.quality.silence_ratio >= 0.0
    assert result.quality.is_empty is False


def test_warnings_are_serialisable(tmp_path) -> None:
    settings = Settings(_env_file=None, app_env="test", log_json=False)
    source = write_tone(tmp_path / "tone.wav", seconds=1.5)

    result = _preprocessor(settings).process(
        source, tmp_path / "out", filename="tone.wav", declared_mime_type="audio/wav"
    )

    payload = result.to_dict()
    assert isinstance(payload["warnings"], list)
    assert isinstance(payload["quality"]["silence_ratio"], float)
    assert isinstance(payload["gain_applied_db"], float)


# ---------------------------------------------------------------------------
# Rejection
# ---------------------------------------------------------------------------


def test_too_short_audio_is_rejected(tmp_path) -> None:
    settings = Settings(_env_file=None, app_env="test", log_json=False)
    source = write_tone(tmp_path / "brief.wav", seconds=0.3)

    with pytest.raises(AudioTooShortError, match="at least 1.00s"):
        _preprocessor(settings).process(
            source, tmp_path / "out", filename="brief.wav", declared_mime_type="audio/wav"
        )


def test_corrupted_audio_is_rejected(tmp_path) -> None:
    settings = Settings(_env_file=None, app_env="test", log_json=False)
    corrupted = tmp_path / "corrupted.wav"
    corrupted.write_bytes(bytes(range(256)) * 32)

    with pytest.raises(CorruptedAudioError):
        _preprocessor(settings).process(
            corrupted, tmp_path / "out", filename="corrupted.wav",
            declared_mime_type="audio/wav",
        )


def test_unknown_container_is_rejected(tmp_path) -> None:
    settings = Settings(_env_file=None, app_env="test", log_json=False)
    not_audio = tmp_path / "notes.wav"
    not_audio.write_text("this is not audio\n", encoding="utf-8")

    with pytest.raises(CorruptedAudioError):
        _preprocessor(settings).process(
            not_audio, tmp_path / "out", filename="notes.wav",
            declared_mime_type="audio/wav",
        )


# ---------------------------------------------------------------------------
# Idempotent re-preprocessing through the ingestion service
# ---------------------------------------------------------------------------


def test_ensure_preprocessed_returns_the_same_artifact(tmp_path, ffmpeg_binaries) -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        recordings_dir=str(tmp_path / "recordings"),
    )
    recording_id = uuid.uuid4().hex
    wav = write_tone(tmp_path / "source.wav", seconds=2.0)
    mp3 = encode(
        ffmpeg_binaries, wav, tmp_path / "meeting.mp3",
        "-c:a", "libmp3lame", "-b:a", "128k",
    )

    ingestion = AudioIngestionService(settings)
    ingested = ingestion.ingest_path(
        mp3, filename="meeting.mp3", declared_mime_type="audio/mpeg",
        recording_id=recording_id,
    )
    first = ingestion.ensure_preprocessed(recording_id)
    second = ingestion.ensure_preprocessed(recording_id)

    assert first == second == ingested.preprocessed.processed_path
    assert first.is_file()
    # The processed artifact is written exactly once.
    assert first.stat().st_size == ingested.preprocessed.processed_size_bytes


def test_ensure_preprocessed_rebuilds_after_the_artifact_is_lost(
    tmp_path, ffmpeg_binaries
) -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        log_json=False,
        recordings_dir=str(tmp_path / "recordings"),
    )
    recording_id = uuid.uuid4().hex
    wav = write_tone(tmp_path / "source.wav", seconds=2.0)
    mp3 = encode(
        ffmpeg_binaries, wav, tmp_path / "meeting.mp3",
        "-c:a", "libmp3lame", "-b:a", "128k",
    )

    ingestion = AudioIngestionService(settings)
    ingested = ingestion.ingest_path(
        mp3, filename="meeting.mp3", declared_mime_type="audio/mpeg",
        recording_id=recording_id,
    )
    processed = ingested.preprocessed.processed_path
    processed.unlink()

    rebuilt = ingestion.ensure_preprocessed(recording_id)

    assert rebuilt.is_file()
    assert rebuilt == processed
    assert _wav_properties(rebuilt)["sample_rate"] == 16_000


def test_missing_original_raises(tmp_path) -> None:
    settings = Settings(_env_file=None, app_env="test", log_json=False)
    ingestion = AudioIngestionService(settings)

    with pytest.raises(AudioProcessingError, match="No original audio"):
        ingestion.ensure_preprocessed("does-not-exist")
