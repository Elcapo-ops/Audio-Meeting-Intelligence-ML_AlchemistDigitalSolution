"""FFmpeg adapter - the single place this codebase shells out to FFmpeg.

Design notes
------------
* Argument lists only (never ``shell=True``), so paths with spaces and non-ASCII
  characters are safe and command injection is impossible.
* ``-xerror`` makes FFmpeg exit on the first decode error, which is how corrupted
  files are detected instead of silently producing a partial waveform.
* Windows: ``CREATE_NO_WINDOW`` keeps console windows from flashing, and binary
  discovery also looks in the winget package directory because a freshly
  installed FFmpeg is not on the PATH of already-running shells.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.domain.audio import AudioFormatInfo
from app.ml.errors import (
    CorruptedAudioError,
    FFmpegNotFoundError,
    PreprocessingError,
    UnsupportedAudioFormatError,
)

_PROBE_TIMEOUT_S = 30.0
_INSTALL_HINT = (
    "Install FFmpeg (>= 6) so that 'ffmpeg' and 'ffprobe' are on PATH:\n"
    "  winget install --id Gyan.FFmpeg -e --accept-package-agreements "
    "--accept-source-agreements\n"
    "Restart the shell afterwards, or set SAMCI_FFMPEG_DIR to the folder that "
    "contains ffmpeg.exe (and ffprobe.exe)."
)


@dataclass(frozen=True, slots=True)
class FFmpegBinaries:
    ffmpeg: Path
    ffprobe: Path
    version: str

    def to_dict(self) -> dict[str, str]:
        return {"ffmpeg": str(self.ffmpeg), "ffprobe": str(self.ffprobe), "version": self.version}


def _exe_name(stem: str) -> str:
    return f"{stem}.exe" if os.name == "nt" else stem


def _candidate_dirs(configured_dir: str | None) -> list[Path]:
    dirs: list[Path] = []
    if configured_dir:
        dirs.append(Path(configured_dir).expanduser())

    found = shutil.which("ffmpeg")
    if found:
        dirs.append(Path(found).parent)

    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            packages = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
            try:
                for match in sorted(packages.glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe"), reverse=True):
                    dirs.append(match.parent)
            except OSError:  # unreadable package dir is not fatal
                pass
        dirs.append(Path("C:/ffmpeg/bin"))
    return dirs


@lru_cache(maxsize=4)
def discover_ffmpeg(configured_dir: str | None = None) -> FFmpegBinaries:
    """Locate ffmpeg/ffprobe and read the version string.

    Raises :class:`FFmpegNotFoundError` with installation instructions.
    """
    for directory in _candidate_dirs(configured_dir):
        ffmpeg = directory / _exe_name("ffmpeg")
        ffprobe = directory / _exe_name("ffprobe")
        if not (ffmpeg.is_file() and ffprobe.is_file()):
            continue
        proc = _run([str(ffmpeg), "-version"], timeout=15.0)
        if proc.returncode != 0:
            continue
        first_line = (proc.stdout or "").splitlines()[0] if proc.stdout else "ffmpeg"
        version = first_line.split(" version ")[-1].split(" ")[0] if " version " in first_line else "unknown"
        return FFmpegBinaries(ffmpeg=ffmpeg, ffprobe=ffprobe, version=version)

    raise FFmpegNotFoundError(f"FFmpeg was not found. {_INSTALL_HINT}")


def _creation_flags() -> int:
    # CREATE_NO_WINDOW exists only on Windows; 0 is accepted everywhere.
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def _run(command: Sequence[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            list(command),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            creationflags=_creation_flags(),
        )
    except FileNotFoundError as exc:  # binary vanished after discovery
        raise FFmpegNotFoundError(f"FFmpeg binary could not be executed. {_INSTALL_HINT}") from exc
    except subprocess.TimeoutExpired as exc:
        raise PreprocessingError(f"FFmpeg did not finish within {timeout:.0f}s.") from exc


def _tail(text: str | None, limit: int = 400) -> str:
    return (text or "").strip()[-limit:]


def probe_audio(
    path: Path | str,
    binaries: FFmpegBinaries,
    *,
    timeout: float = _PROBE_TIMEOUT_S,
) -> AudioFormatInfo:
    """Read container/stream facts with ffprobe and validate the audio stream."""
    source = Path(path)
    if not source.is_file():
        raise PreprocessingError(f"Input file does not exist: {source}")

    proc = _run(
        [
            str(binaries.ffprobe),
            "-v", "error",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            str(source),
        ],
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise CorruptedAudioError(
            "The file could not be read as audio (ffprobe failed). "
            f"Details: {_tail(proc.stderr) or 'unknown error'}"
        )

    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise CorruptedAudioError("ffprobe returned unreadable metadata.") from exc

    streams = [s for s in payload.get("streams", []) if s.get("codec_type") == "audio"]
    if not streams:
        raise UnsupportedAudioFormatError(
            "The file contains no audio stream. Supported formats: MP3, WAV, M4A."
        )

    stream = streams[0]
    container = payload.get("format", {})
    raw_duration = container.get("duration") or stream.get("duration")
    try:
        duration_s = float(raw_duration) if raw_duration is not None else 0.0
    except (TypeError, ValueError):
        duration_s = 0.0

    try:
        sample_rate = int(stream.get("sample_rate") or 0)
        channels = int(stream.get("channels") or 0)
    except (TypeError, ValueError) as exc:
        raise CorruptedAudioError("Audio stream declares invalid sample rate/channels.") from exc

    raw_bit_rate = container.get("bit_rate") or stream.get("bit_rate")
    try:
        bit_rate = int(raw_bit_rate) if raw_bit_rate is not None else None
    except (TypeError, ValueError):
        bit_rate = None

    if sample_rate <= 0 or channels <= 0:
        raise CorruptedAudioError("Audio stream reports no usable sample rate or channel count.")

    return AudioFormatInfo(
        container=str(container.get("format_name") or "unknown"),
        codec=str(stream.get("codec_name") or "unknown"),
        sample_rate=sample_rate,
        channels=channels,
        duration_s=max(0.0, duration_s),
        bit_rate=bit_rate,
    )


def decode_to_wav(
    source: Path | str,
    destination: Path | str,
    binaries: FFmpegBinaries,
    *,
    sample_rate: int = 16000,
    channels: int = 1,
    filters: Sequence[str] = (),
    timeout: float = 3600.0,
) -> None:
    """Decode ``source`` into 16-bit PCM WAV at the requested rate/channels.

    ``filters`` is an ordered FFmpeg audio filter chain (e.g. denoise, then gain).
    """
    source_path = Path(source)
    destination_path = Path(destination)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    if destination_path.exists():
        destination_path.unlink()

    command = [
        str(binaries.ffmpeg),
        "-hide_banner",
        "-nostdin",
        "-loglevel", "error",
        # Stop at the first decode error: a corrupted file must fail, not produce
        # a silently truncated waveform.
        "-xerror",
        "-y",
        "-i", str(source_path),
        "-vn",
        # Strip container metadata (author, device, GPS) from the artifact.
        "-map_metadata", "-1",
        "-ac", str(channels),
        "-ar", str(sample_rate),
        "-c:a", "pcm_s16le",
    ]
    if filters:
        command.extend(["-af", ",".join(filters)])
    command.append(str(destination_path))

    proc = _run(command, timeout=timeout)
    if proc.returncode != 0:
        raise PreprocessingError(
            "FFmpeg could not decode the audio. "
            f"Details: {_tail(proc.stderr) or f'exit code {proc.returncode}'}"
        )

    if not destination_path.is_file() or destination_path.stat().st_size <= 44:
        raise PreprocessingError("FFmpeg produced no audio output.")

    # Reject a file that decodes to nothing usable (e.g. a header-only WAV).
    produced = probe_audio(destination_path, binaries)
    if produced.duration_s <= 0:
        raise PreprocessingError("Decoded audio has zero duration.")
