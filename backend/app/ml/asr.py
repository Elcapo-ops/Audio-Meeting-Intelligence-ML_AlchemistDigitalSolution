"""Faster-Whisper transcription.

Audio handling
--------------
The preprocessed artifact (16 kHz mono PCM WAV) is read with SoundFile into a
``float32`` array and passed to Faster-Whisper as an array. Faster-Whisper would
otherwise decode the file with PyAV, which both repeats work already done and is
broken here: Faster-Whisper 1.2.1 calls ``av.open(metadata_errors=...)``, a
keyword PyAV 19 removed. Reading the array also guarantees the model receives
exactly the canonical samples.

Nothing is invented: timestamps and text come from the model untouched, and
``confidence`` is only derived from ``avg_logprob`` (see
:func:`app.domain.transcript.segment_confidence`). Missing model values stay
``None``.
"""

from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import structlog

from app.core.config import Settings
from app.domain.transcript import (
    ASRModelInfo,
    LanguageDetection,
    ProgressEvent,
    TranscriptionMetrics,
    TranscriptionResult,
    TranscriptSegment,
    TranscriptWord,
    segment_confidence,
)
from app.ml.base import ProgressCallback
from app.ml.errors import (
    EmptyTranscriptError,
    InvalidAudioInputError,
    ModelUnavailableError,
    TranscriptionFailedError,
)
from app.ml.registry import LoadedModel, WhisperModelRegistry, is_cuda_library_error

EXPECTED_SAMPLE_RATE = 16_000
_MAX_LANGUAGE_ALTERNATIVES = 3
_LANGUAGE_CONFIDENCE_WARNING = 0.5

_log = structlog.get_logger("app.ml.asr")


def _finite(value: object) -> float | None:
    """Keep a real model number, drop anything NaN/Inf/None."""
    if value is None:
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _clamp_probability(value: object) -> float | None:
    number = _finite(value)
    return None if number is None else round(max(0.0, min(1.0, number)), 4)


def load_canonical_audio(audio_path: Path | str) -> np.ndarray:
    """Read the preprocessed WAV, enforcing 16 kHz mono as the pipeline promises."""
    path = Path(audio_path)
    if not path.is_file():
        raise InvalidAudioInputError(f"Audio file does not exist: {path}")

    try:
        info = sf.info(str(path))
    except Exception as exc:
        raise InvalidAudioInputError(f"{path} is not a readable WAV: {exc}") from exc

    if info.samplerate != EXPECTED_SAMPLE_RATE:
        raise InvalidAudioInputError(
            f"Expected {EXPECTED_SAMPLE_RATE} Hz audio, got {info.samplerate} Hz. "
            "Run the preprocessing step first (app.cli.preprocess)."
        )
    if info.channels != 1:
        raise InvalidAudioInputError(
            f"Expected mono audio, got {info.channels} channels. "
            "Run the preprocessing step first (app.cli.preprocess)."
        )

    try:
        samples, rate = sf.read(str(path), dtype="float32", always_2d=False)
    except Exception as exc:
        raise InvalidAudioInputError(f"{path} could not be decoded: {exc}") from exc

    if rate != EXPECTED_SAMPLE_RATE:
        raise InvalidAudioInputError(f"Decoded sample rate {rate} Hz is not {EXPECTED_SAMPLE_RATE} Hz.")
    audio = np.ascontiguousarray(samples, dtype=np.float32).reshape(-1)
    if audio.size == 0:
        raise InvalidAudioInputError(f"{path} contains no samples.")
    return audio


class WhisperTranscriber:
    """Reusable transcription service backed by Faster-Whisper.

    Implements :class:`app.ml.base.Transcriber`. The model is loaded (and
    possibly downloaded) on the first ``transcribe`` call, never at import or
    application start-up.

    On a CUDA failure caused by missing runtime libraries, ``asr_device="auto"``
    falls back to CPU once and records the reason in ``result.warnings``.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        registry: WhisperModelRegistry | None = None,
    ) -> None:
        self._settings = settings
        self._registry = registry or WhisperModelRegistry(settings)

    @property
    def registry(self) -> WhisperModelRegistry:
        return self._registry

    def transcribe(
        self,
        audio_path: Path | str,
        *,
        language: str | None = None,
        progress: ProgressCallback | None = None,
    ) -> TranscriptionResult:
        path = Path(audio_path)
        audio = load_canonical_audio(path)

        requested_language = language if language is not None else self._settings.asr_language
        loaded = self._registry.load()

        started = time.perf_counter()
        try:
            segments, detected, raw_info, warnings = self._run(
                loaded, audio, requested_language, progress
            )
        except Exception as exc:
            if (
                loaded.spec.device == "cuda"
                and self._settings.asr_device == "auto"
                and is_cuda_library_error(exc)
            ):
                loaded = self._registry.use_cpu_fallback(f"{type(exc).__name__}: {exc}")
                warnings = (f"CUDA unavailable: {type(exc).__name__}: {exc}",)
                started = time.perf_counter()
                try:
                    segments, detected, raw_info, extra = self._run(
                        loaded, audio, requested_language, progress
                    )
                except Exception as retry_exc:
                    raise TranscriptionFailedError(
                        f"Transcription failed on the CPU fallback: "
                        f"{type(retry_exc).__name__}: {retry_exc}"
                    ) from retry_exc
                warnings = (*warnings, *extra)
            else:
                raise TranscriptionFailedError(
                    f"Transcription failed: {type(exc).__name__}: {exc}"
                ) from exc

        inference_time_s = time.perf_counter() - started
        if not segments:
            raise EmptyTranscriptError(
                f"The model produced no transcript segments for {path.name}. "
                "The recording may contain only noise or silence."
            )

        audio_duration_s = _finite(getattr(raw_info, "duration", None)) or 0.0
        return TranscriptionResult(
            audio_path=path.resolve(),
            language=detected,
            segments=segments,
            model=ASRModelInfo(
                model=loaded.spec.model,
                device=loaded.spec.device,
                compute_type=loaded.spec.compute_type,
                beam_size=self._settings.asr_beam_size,
                vad_filter=self._settings.asr_vad_filter,
                word_timestamps=self._settings.asr_word_timestamps,
            ),
            metrics=TranscriptionMetrics(
                inference_time_s=inference_time_s,
                audio_duration_s=audio_duration_s,
                audio_duration_after_vad_s=_finite(getattr(raw_info, "duration_after_vad", None)),
                realtime_factor=(
                    audio_duration_s / inference_time_s if inference_time_s > 0 else None
                ),
                segment_count=len(segments),
                character_count=sum(len(segment.text.strip()) for segment in segments),
                word_count=sum(len(segment.text.split()) for segment in segments),
            ),
            warnings=warnings,
        )

    # -- internals ---------------------------------------------------------

    def _run(
        self,
        loaded: LoadedModel,
        audio: np.ndarray,
        requested_language: str | None,
        progress: ProgressCallback | None,
    ) -> tuple[tuple[TranscriptSegment, ...], LanguageDetection, object, tuple[str, ...]]:
        """Run inference and consume the lazy segment generator.

        Faster-Whisper returns a generator, so runtime errors surface while
        iterating - the loop stays inside the caller's ``try`` for that reason.
        """
        raw_segments, info = loaded.model.transcribe(
            audio,
            language=requested_language,
            beam_size=self._settings.asr_beam_size,
            vad_filter=self._settings.asr_vad_filter,
            word_timestamps=self._settings.asr_word_timestamps,
        )

        detected_language = getattr(info, "language", None)
        duration = _finite(getattr(info, "duration", None)) or 0.0
        language = self._language_detection(info, requested_language, detected_language)

        segments: list[TranscriptSegment] = []
        for index, raw in enumerate(raw_segments):
            segments.append(
                TranscriptSegment(
                    start_time=float(raw.start),
                    end_time=float(raw.end),
                    text=raw.text,
                    confidence=segment_confidence(_finite(getattr(raw, "avg_logprob", None))),
                    language=detected_language,
                    avg_logprob=_finite(getattr(raw, "avg_logprob", None)),
                    no_speech_prob=_finite(getattr(raw, "no_speech_prob", None)),
                    compression_ratio=_finite(getattr(raw, "compression_ratio", None)),
                    temperature=_finite(getattr(raw, "temperature", None)),
                    segment_id=_segment_id(raw, index),
                    words=_words(raw),
                )
            )
            if progress is not None:
                processed = float(raw.end)
                progress(
                    ProgressEvent(
                        processed_s=processed,
                        total_s=duration or None,
                        ratio=min(1.0, processed / duration) if duration > 0 else 0.0,
                        segment_count=len(segments),
                    )
                )

        warnings = list(loaded.warnings)
        probability = language.probability
        if probability is not None and probability < _LANGUAGE_CONFIDENCE_WARNING:
            warnings.append(
                f"Low language-detection confidence ({probability:.2f} for {language.language!r}); "
                "pass an explicit language to skip detection."
            )

        return tuple(segments), language, info, tuple(warnings)

    @staticmethod
    def _language_detection(
        info: object, requested_language: str | None, detected_language: str | None
    ) -> LanguageDetection:
        raw_alternatives = getattr(info, "all_language_probs", None) or ()
        alternatives: list[tuple[str, float]] = []
        for entry in raw_alternatives:
            try:
                code, prob = entry
            except (TypeError, ValueError):
                continue
            probability = _finite(prob)
            if probability is None or not isinstance(code, str):
                continue
            alternatives.append((code, probability))
            if len(alternatives) == _MAX_LANGUAGE_ALTERNATIVES:
                break

        return LanguageDetection(
            language=detected_language,
            probability=_finite(getattr(info, "language_probability", None)),
            requested_language=requested_language,
            alternatives=tuple(alternatives),
        )


def _segment_id(raw: object, index: int) -> int | None:
    value = getattr(raw, "id", None)
    try:
        return int(value) if value is not None else index
    except (TypeError, ValueError):
        return index


def _words(raw: object) -> tuple[TranscriptWord, ...]:
    raw_words = getattr(raw, "words", None) or ()
    words: list[TranscriptWord] = []
    for word in raw_words:
        words.append(
            TranscriptWord(
                start_time=float(word.start),
                end_time=float(word.end),
                text=word.word,
                confidence=_clamp_probability(getattr(word, "probability", None)),
            )
        )
    return tuple(words)


__all__ = [
    "EXPECTED_SAMPLE_RATE",
    "ModelUnavailableError",
    "WhisperTranscriber",
    "load_canonical_audio",
]
