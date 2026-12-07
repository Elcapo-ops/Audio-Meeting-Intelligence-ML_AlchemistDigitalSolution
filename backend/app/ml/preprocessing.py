"""Reusable audio preprocessing: decode, normalize, optionally denoise, inspect.

Pipeline (every step is real work, nothing is simulated):

1. ``ffprobe``  -> actual container/codec/rate/channels/duration (validates audio)
2. ``ffmpeg``   -> canonical 16 kHz mono PCM WAV in a private temp directory
3. ``librosa``  -> duration, peak/RMS level, silence ratio, clipping, DC offset
4. validation   -> empty / too-short recordings raise typed errors
5. ``ffmpeg``   -> optional single pass applying denoise + peak-safe gain
6. cleanup      -> temp workspace always removed, even on failure

The original file is never modified: the caller keeps it and receives the path of
the processed artifact.
"""

from __future__ import annotations

import hashlib
import math
import shutil
import tempfile
import time
from pathlib import Path

import librosa
import numpy as np
import structlog

from app.domain.audio import (
    SILENCE_FLOOR_DBFS,
    AudioFormatInfo,
    AudioQualityReport,
    OriginalFileInfo,
    PreprocessingOptions,
    PreprocessingResult,
    round3,
)
from app.ml.errors import (
    AudioProcessingError,
    AudioTooShortError,
    CorruptedAudioError,
    EmptyAudioError,
    PreprocessingError,
)
from app.ml.media import FFmpegBinaries, decode_to_wav, discover_ffmpeg, probe_audio

_log = structlog.get_logger("app.ml.preprocessing")

# Frames below this level count as silence when measuring the silence ratio.
_SILENCE_TOP_DB = 40.0
_CLIP_THRESHOLD = 0.999
_EMPTY_PEAK_DBFS = -70.0
_MIN_AUDIBLE_SECONDS = 0.1


def _dbfs(amplitude: float) -> float:
    if not math.isfinite(amplitude) or amplitude <= 1e-12:
        return SILENCE_FLOOR_DBFS
    return max(SILENCE_FLOOR_DBFS, min(0.0, 20.0 * math.log10(amplitude)))


def analyze_audio(path: Path | str) -> AudioQualityReport:
    """Measure duration and level metrics with Librosa.

    Raises :class:`CorruptedAudioError` if the decoded file cannot be read.
    """
    try:
        samples, sample_rate = librosa.load(str(path), sr=None, mono=True)
    except Exception as exc:  # soundfile/audioread backend failure
        raise CorruptedAudioError(f"Decoded audio could not be analysed: {exc}") from exc

    if sample_rate <= 0 or samples.size == 0:
        raise EmptyAudioError("The recording contains no samples.")

    duration_s = float(samples.size) / float(sample_rate)
    peak = float(np.max(np.abs(samples)))
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    clipping_ratio = float(np.mean(np.abs(samples) >= _CLIP_THRESHOLD))
    dc_offset = float(np.mean(samples))

    peak_dbfs = _dbfs(peak)

    if peak <= 1e-12:
        # Digital silence: librosa.effects.split treats an all-zero signal as a
        # single audible interval, so the ratio has to be stated explicitly.
        silence_ratio = 1.0
    else:
        # Frame-level voice/silence split (25 ms window, 10 ms hop).
        frame_length = max(64, int(0.025 * sample_rate))
        hop_length = max(16, int(0.010 * sample_rate))
        intervals = librosa.effects.split(
            samples, top_db=_SILENCE_TOP_DB, frame_length=frame_length, hop_length=hop_length
        )
        audible_samples = int(sum(int(end) - int(start) for start, end in intervals))
        silence_ratio = 1.0 - min(1.0, audible_samples / float(samples.size))
    rms_dbfs = _dbfs(rms)
    is_empty = (
        duration_s < _MIN_AUDIBLE_SECONDS
        or peak_dbfs <= _EMPTY_PEAK_DBFS
        or (silence_ratio >= 0.995 and rms_dbfs <= -60.0)
    )

    return AudioQualityReport(
        duration_s=duration_s,
        peak_dbfs=peak_dbfs,
        rms_dbfs=rms_dbfs,
        silence_ratio=max(0.0, min(1.0, silence_ratio)),
        clipping_ratio=max(0.0, min(1.0, clipping_ratio)),
        dc_offset=dc_offset,
        is_empty=is_empty,
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compute_safe_gain_db(quality: AudioQualityReport, options: PreprocessingOptions) -> float:
    """Gain that reaches the target peak without ever exceeding it.

    Attenuates loud audio, amplifies quiet audio up to ``max_gain_db``, and never
    applies a gain larger than needed to hit ``target_peak_dbfs``.
    """
    if not options.normalize:
        return 0.0
    needed = options.target_peak_dbfs - quality.peak_dbfs
    if needed < 0:
        # Never boost, only attenuate, when the source is already above target.
        return max(needed, -60.0)
    return min(needed, options.max_gain_db)


def build_filter_chain(options: PreprocessingOptions, gain_db: float) -> list[str]:
    """Ordered FFmpeg audio filters: denoise first, then gain."""
    filters: list[str] = []
    if options.noise_reduction:
        filters.append(
            f"afftdn=nr={options.noise_reduction_db:g}:nf={options.noise_floor_dbfs:g}"
        )
    if abs(gain_db) >= 0.1:
        filters.append(f"volume={gain_db:.2f}dB")
    return filters


class AudioPreprocessor:
    """Decode, normalize, inspect and validate one recording.

    Parameters
    ----------
    binaries:
        Resolved FFmpeg binaries. Defaults to discovery via :func:`discover_ffmpeg`.
    options:
        Processing knobs; defaults to :class:`PreprocessingOptions`.
    temp_dir:
        Where the private scratch directory is created. Defaults to the OS temp
        directory. The scratch directory is always removed before returning.
    """

    def __init__(
        self,
        *,
        binaries: FFmpegBinaries | None = None,
        options: PreprocessingOptions | None = None,
        temp_dir: Path | str | None = None,
        ffmpeg_dir: str | None = None,
    ) -> None:
        self._binaries = binaries or discover_ffmpeg(ffmpeg_dir)
        self._options = options or PreprocessingOptions()
        self._temp_dir = Path(temp_dir) if temp_dir is not None else None

    @property
    def binaries(self) -> FFmpegBinaries:
        return self._binaries

    @property
    def options(self) -> PreprocessingOptions:
        return self._options

    def process(
        self,
        source: Path | str,
        output_dir: Path | str,
        *,
        filename: str | None = None,
        declared_mime_type: str | None = None,
    ) -> PreprocessingResult:
        """Process ``source`` and write ``audio.wav`` into ``output_dir``."""
        source_path = Path(source)
        output_path = Path(output_dir)
        if not source_path.is_file():
            raise AudioProcessingError(f"Input file does not exist: {source_path}")

        started = time.perf_counter()
        options = self._options
        warnings: list[str] = []

        original_info = self._describe_original(source_path, filename, declared_mime_type)
        self._validate_duration(original_info.format)

        output_path.mkdir(parents=True, exist_ok=True)
        scratch = Path(
            tempfile.mkdtemp(
                prefix="samci-preprocess-",
                dir=str(self._temp_dir) if self._temp_dir is not None else None,
            )
        )
        try:
            canonical = scratch / "canonical.wav"
            decode_timeout = self._decode_timeout(original_info.format.duration_s)
            decode_to_wav(
                source_path,
                canonical,
                self._binaries,
                sample_rate=options.target_sample_rate,
                channels=options.target_channels,
                timeout=decode_timeout,
            )

            quality = analyze_audio(canonical)
            if quality.is_empty:
                raise EmptyAudioError(
                    "The recording contains no usable audio "
                    f"(peak {quality.peak_dbfs:.1f} dBFS, {quality.silence_ratio:.0%} silence)."
                )
            if quality.duration_s < options.min_duration_s:
                raise AudioTooShortError(
                    f"Recording is {quality.duration_s:.2f}s; at least "
                    f"{options.min_duration_s:.2f}s is required."
                )

            self._collect_quality_warnings(warnings, original_info.format, quality, options)
            needed_gain_db = options.target_peak_dbfs - quality.peak_dbfs
            gain_db = compute_safe_gain_db(quality, options)
            if options.normalize and needed_gain_db > options.max_gain_db:
                warnings.append(
                    f"Normalization gain limited to {options.max_gain_db:.0f} dB "
                    "(source level is very low)."
                )
            filters = build_filter_chain(options, gain_db)

            final_path = output_path / "audio.wav"
            if filters:
                decode_to_wav(
                    canonical,
                    final_path,
                    self._binaries,
                    sample_rate=options.target_sample_rate,
                    channels=options.target_channels,
                    filters=filters,
                    timeout=decode_timeout,
                )
                final_quality = analyze_audio(final_path)
            else:
                shutil.move(str(canonical), str(final_path))
                final_quality = quality

            if final_quality.is_empty:
                raise EmptyAudioError(
                    "Audio is empty after preprocessing "
                    f"(peak {final_quality.peak_dbfs:.1f} dBFS)."
                )

            processing_time_s = time.perf_counter() - started
            result = PreprocessingResult(
                original=original_info,
                processed_path=final_path.resolve(),
                sample_rate=options.target_sample_rate,
                channels=options.target_channels,
                duration_s=round3(final_quality.duration_s),
                processing_time_s=round3(processing_time_s),
                warnings=tuple(warnings),
                quality=final_quality,
                applied_filters=tuple(filters),
                gain_applied_db=round3(gain_db) if filters else 0.0,
                processed_size_bytes=final_path.stat().st_size,
                processed_sha256=_sha256(final_path),
            )

            _log.info(
                "audio.preprocessed",
                source=str(source_path),
                processed=str(result.processed_path),
                duration_s=result.duration_s,
                sample_rate=result.sample_rate,
                channels=result.channels,
                gain_db=result.gain_applied_db,
                filters=list(result.applied_filters),
                warnings=len(result.warnings),
                processing_time_s=result.processing_time_s,
            )
            return result
        except AudioProcessingError:
            _log.warning("audio.preprocessing_failed", source=str(source_path))
            raise
        except Exception as exc:  # unexpected library failure
            _log.exception("audio.preprocessing_crashed", source=str(source_path))
            raise PreprocessingError(f"Audio preprocessing failed: {exc}") from exc
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    # -- internals ---------------------------------------------------------

    def _describe_original(
        self,
        source_path: Path,
        filename: str | None,
        declared_mime_type: str | None,
    ) -> OriginalFileInfo:
        fmt = probe_audio(source_path, self._binaries)
        display_name = filename or source_path.name
        return OriginalFileInfo(
            filename=display_name,
            extension=Path(display_name).suffix.lower(),
            declared_mime_type=declared_mime_type,
            size_bytes=source_path.stat().st_size,
            sha256=_sha256(source_path),
            format=fmt,
        )

    def _validate_duration(self, fmt: AudioFormatInfo) -> None:
        # ffprobe may not know the duration for some streams; the decoded file is
        # authoritative and is checked again after decoding.
        if fmt.duration_s > 0 and fmt.duration_s < self._options.min_duration_s:
            raise AudioTooShortError(
                f"Recording is {fmt.duration_s:.2f}s; at least "
                f"{self._options.min_duration_s:.2f}s is required."
            )

    def _decode_timeout(self, duration_s: float) -> float:
        # Generous but bounded: decoding is far faster than realtime, yet a
        # pathological file must not hang a worker forever.
        return max(120.0, duration_s * 4.0 + 60.0)

    def _collect_quality_warnings(
        self,
        warnings: list[str],
        fmt: AudioFormatInfo,
        quality: AudioQualityReport,
        options: PreprocessingOptions,
    ) -> None:
        if fmt.channels > 1:
            warnings.append(f"Downmixed {fmt.channels} channels to mono.")
        if fmt.sample_rate != options.target_sample_rate:
            warnings.append(
                f"Resampled from {fmt.sample_rate} Hz to {options.target_sample_rate} Hz."
            )
        if 0 < quality.duration_s < options.short_duration_s:
            warnings.append(
                f"Recording is unusually short ({quality.duration_s:.1f}s); "
                "transcription and diarization may be unreliable."
            )
        if quality.clipping_ratio > 0.001:
            warnings.append(
                f"Source audio clips on {quality.clipping_ratio:.2%} of samples; "
                "recording level was too hot."
            )
        if quality.silence_ratio > 0.7:
            warnings.append(f"Audio is {quality.silence_ratio:.0%} silence.")
