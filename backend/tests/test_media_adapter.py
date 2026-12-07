"""FFmpeg adapter: binary discovery and real content probing."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.ml import media as media_module
from app.ml.errors import CorruptedAudioError, FFmpegNotFoundError
from app.ml.media import FFmpegBinaries, discover_ffmpeg, probe_audio


def test_discover_ffmpeg_finds_binaries(ffmpeg_binaries: FFmpegBinaries) -> None:
    assert ffmpeg_binaries.ffmpeg.is_file()
    assert ffmpeg_binaries.ffprobe.is_file()
    assert ffmpeg_binaries.version


def test_discover_ffmpeg_is_cached() -> None:
    assert discover_ffmpeg() is discover_ffmpeg()


def test_probe_reports_wav_format(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries
) -> None:
    info = probe_audio(audio_files["wav"], ffmpeg_binaries)

    assert "wav" in info.container
    assert info.codec.startswith("pcm_")
    assert info.sample_rate == 44_100
    assert info.channels == 2
    assert info.duration_s == pytest.approx(3.0, abs=0.1)


def test_probe_detects_real_container_not_extension(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries, tmp_path: Path
) -> None:
    disguised = tmp_path / "misleading.mp3"
    disguised.write_bytes(audio_files["wav"].read_bytes())

    info = probe_audio(disguised, ffmpeg_binaries)

    assert "wav" in info.container


def test_probe_rejects_non_audio(
    audio_files: dict[str, Path], ffmpeg_binaries: FFmpegBinaries
) -> None:
    with pytest.raises(CorruptedAudioError):
        probe_audio(audio_files["corrupted"], ffmpeg_binaries)


def test_probe_missing_file_raises(tmp_path: Path, ffmpeg_binaries: FFmpegBinaries) -> None:
    from app.ml.errors import PreprocessingError

    with pytest.raises(PreprocessingError, match="does not exist"):
        probe_audio(tmp_path / "ghost.wav", ffmpeg_binaries)


def test_bogus_configured_dir_falls_back_to_discovery(tmp_path: Path) -> None:
    """A wrong SAMCI_FFMPEG_DIR must not break a machine that has FFmpeg on PATH."""
    assert discover_ffmpeg(str(tmp_path)).ffmpeg.is_file()


def test_discovery_error_explains_how_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(media_module, "_candidate_dirs", lambda configured: [])
    discover_ffmpeg.cache_clear()
    try:
        with pytest.raises(FFmpegNotFoundError, match="winget install"):
            discover_ffmpeg()
    finally:
        discover_ffmpeg.cache_clear()
