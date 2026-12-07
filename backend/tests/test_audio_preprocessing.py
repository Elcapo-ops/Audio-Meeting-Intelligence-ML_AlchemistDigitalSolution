"""AudioPreprocessor: formats, validation, normalization, cleanup."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from app.domain.audio import PreprocessingOptions
from app.ml.errors import (
    AudioProcessingError,
    AudioTooShortError,
    CorruptedAudioError,
    EmptyAudioError,
)
from app.ml.media import FFmpegBinaries
from app.ml.preprocessing import AudioPreprocessor, analyze_audio

from tests.audio_helpers import write_tone


def peak_dbfs(path: Path) -> float:
    """Independent measurement (SoundFile + NumPy), not the module under test."""
    data, _ = sf.read(str(path), dtype="float32", always_2d=True)
    peak = float(np.max(np.abs(data)))
    return 20.0 * math.log10(peak) if peak > 0 else -120.0


def make_preprocessor(
    binaries: FFmpegBinaries,
    tmp_path: Path,
    **option_overrides: object,
) -> AudioPreprocessor:
    options = PreprocessingOptions(**option_overrides)
    return AudioPreprocessor(binaries=binaries, options=options, temp_dir=tmp_path)


@pytest.mark.parametrize("fixture_key", ["wav", "mp3", "m4a"])
def test_supported_formats_become_16k_mono(
    fixture_key: str, audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    preprocessor = make_preprocessor(ffmpeg_binaries, tmp_path, short_duration_s=0.5)

    result = preprocessor.process(audio_files[fixture_key], tmp_path / "out")

    assert result.processed_path.is_file()
    assert result.sample_rate == 16_000
    assert result.channels == 1
    assert result.duration_s == pytest.approx(3.0, abs=0.15)
    assert result.processing_time_s > 0
    assert result.processed_size_bytes > 44

    data, rate = sf.read(str(result.processed_path), dtype="float32", always_2d=True)
    assert rate == 16_000
    assert data.shape[1] == 1


def test_original_metadata_is_reported(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    result = make_preprocessor(ffmpeg_binaries, tmp_path).process(
        audio_files["mp3"], tmp_path / "out", filename="board_sync.mp3", declared_mime_type="audio/mpeg"
    )

    original = result.original
    assert original.filename == "board_sync.mp3"
    assert original.extension == ".mp3"
    assert original.declared_mime_type == "audio/mpeg"
    assert original.size_bytes == audio_files["mp3"].stat().st_size
    assert original.format.codec == "mp3"
    assert "mp3" in original.format.container
    assert original.format.channels == 2
    assert original.format.sample_rate == 44_100
    assert len(original.sha256) == 64


def test_source_file_is_not_modified(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    source = audio_files["wav"]
    before = hashlib.sha256(source.read_bytes()).hexdigest()

    make_preprocessor(ffmpeg_binaries, tmp_path).process(source, tmp_path / "out")

    assert hashlib.sha256(source.read_bytes()).hexdigest() == before


def test_very_short_recording_is_rejected(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    with pytest.raises(AudioTooShortError):
        make_preprocessor(ffmpeg_binaries, tmp_path).process(
            audio_files["too_short"], tmp_path / "out"
        )


def test_unusually_short_recording_produces_warning(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    result = make_preprocessor(ffmpeg_binaries, tmp_path).process(
        audio_files["short"], tmp_path / "out"
    )

    assert any("unusually short" in warning for warning in result.warnings)


def test_silent_recording_is_rejected_as_empty(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    with pytest.raises(EmptyAudioError):
        make_preprocessor(ffmpeg_binaries, tmp_path).process(audio_files["silent"], tmp_path / "out")


def test_corrupted_file_is_rejected(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    with pytest.raises(CorruptedAudioError):
        make_preprocessor(ffmpeg_binaries, tmp_path).process(
            audio_files["corrupted"], tmp_path / "out"
        )


def test_text_file_with_audio_extension_is_rejected(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    with pytest.raises(CorruptedAudioError):
        make_preprocessor(ffmpeg_binaries, tmp_path).process(
            audio_files["not_audio"], tmp_path / "out"
        )


def test_missing_file_is_rejected(ffmpeg_binaries: FFmpegBinaries, tmp_path: Path) -> None:
    with pytest.raises(AudioProcessingError):
        make_preprocessor(ffmpeg_binaries, tmp_path).process(
            tmp_path / "nope.mp3", tmp_path / "out"
        )


def test_temp_workspace_is_cleaned_even_on_failure(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    options = PreprocessingOptions()

    preprocessor = AudioPreprocessor(binaries=ffmpeg_binaries, options=options, temp_dir=scratch)
    preprocessor.process(audio_files["wav"], tmp_path / "out")
    assert list(scratch.iterdir()) == [], "scratch directory must be empty after success"

    with pytest.raises(CorruptedAudioError):
        preprocessor.process(audio_files["corrupted"], tmp_path / "out2")
    assert list(scratch.iterdir()) == [], "scratch directory must be empty after failure"


def test_quiet_audio_is_normalised_towards_target_peak(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    result = make_preprocessor(
        ffmpeg_binaries, tmp_path, max_gain_db=60.0, target_peak_dbfs=-1.0
    ).process(audio_files["quiet"], tmp_path / "out")

    assert result.gain_applied_db > 0
    assert peak_dbfs(result.processed_path) == pytest.approx(-1.0, abs=1.5)
    assert result.quality.peak_dbfs <= 0.0


def test_loud_audio_is_attenuated_and_never_clips(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    result = make_preprocessor(ffmpeg_binaries, tmp_path).process(audio_files["loud"], tmp_path / "out")

    assert result.gain_applied_db < 0
    assert peak_dbfs(result.processed_path) <= -0.5
    assert result.quality.clipping_ratio == 0


def test_noise_reduction_filter_is_applied(
    ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    source = write_tone(tmp_path / "noisy.wav", seconds=2.0, amplitude=0.2)
    preprocessor = make_preprocessor(
        ffmpeg_binaries, tmp_path, noise_reduction=True, noise_reduction_db=15.0
    )

    result = preprocessor.process(source, tmp_path / "out")

    assert any(filter_.startswith("afftdn") for filter_ in result.applied_filters)
    assert result.sample_rate == 16_000
    assert result.duration_s == pytest.approx(2.0, abs=0.15)


def test_noise_reduction_is_off_by_default(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    result = make_preprocessor(ffmpeg_binaries, tmp_path).process(audio_files["wav"], tmp_path / "out")

    assert not any("afftdn" in filter_ for filter_ in result.applied_filters)


def test_stereo_downmix_and_resample_are_reported(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    result = make_preprocessor(ffmpeg_binaries, tmp_path).process(audio_files["wav"], tmp_path / "out")

    joined = " ".join(result.warnings)
    assert "Downmixed 2 channels to mono" in joined
    assert "Resampled from 44100 Hz to 16000 Hz" in joined


def test_result_is_json_serializable(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    result = make_preprocessor(ffmpeg_binaries, tmp_path).process(audio_files["wav"], tmp_path / "out")

    payload = json.dumps(result.to_dict(), allow_nan=False)

    decoded = json.loads(payload)
    assert decoded["sample_rate"] == 16_000
    assert decoded["channels"] == 1
    assert decoded["duration_s"] > 0
    assert isinstance(decoded["warnings"], list)
    assert decoded["original"]["filename"] == "meeting.wav"


def test_digital_silence_reports_full_silence_ratio(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries
) -> None:
    report = analyze_audio(audio_files["silent"])

    assert report.is_empty is True
    assert report.silence_ratio == 1.0
    assert report.peak_dbfs == -120.0


def test_analyze_audio_reports_silence_ratio(
    ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    tone = write_tone(tmp_path / "half.wav", seconds=2.0, amplitude=0.2, channels=1)
    # Concatenate 1s of tone + 1s of silence.
    tone_data, rate = sf.read(str(tone), dtype="float32")
    padded = np.concatenate([tone_data[: rate // 2], np.zeros(rate // 2, dtype=np.float32)])
    mixed = tmp_path / "mixed.wav"
    sf.write(str(mixed), padded, rate, subtype="PCM_16")

    report = analyze_audio(mixed)

    assert 0.35 <= report.silence_ratio <= 0.65
    assert report.is_empty is False
    assert report.peak_dbfs < 0
