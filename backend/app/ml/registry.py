"""Lazy, cached Faster-Whisper model loading.

The application must start without loading or downloading a model, so
Faster-Whisper is imported inside :meth:`WhisperModelRegistry.load` and nothing
here runs at import time.

Device/compute-type resolution
------------------------------
* ``auto`` device prefers CUDA when CTranslate2 reports a device. That is not
  sufficient on Windows: a CUDA device can be listed while ``cublas64_12.dll`` /
  cuDNN are missing, and the failure only appears on the first encode. The
  transcriber therefore falls back to CPU once, using
  :meth:`WhisperModelRegistry.use_cpu_fallback`, and records a warning.
* ``auto`` compute type maps to ``float16`` on CUDA and ``int8`` on CPU.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import structlog

from app.core.config import Settings
from app.ml.errors import ModelUnavailableError

_log = structlog.get_logger("app.ml.registry")

_CUDA_LIBRARY_MARKERS = (
    "cublas",
    "cudnn",
    "cannot be loaded",
    "cuda driver",
    "no cuda-capable device",
    "libcublas",
)


def is_cuda_library_error(exc: BaseException) -> bool:
    """True when a failure looks like missing CUDA runtime libraries."""
    message = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in message for marker in _CUDA_LIBRARY_MARKERS)


def cuda_device_count() -> int:
    try:
        import ctranslate2
    except Exception:  # pragma: no cover - import error surfaces at load
        return 0
    try:
        return int(ctranslate2.get_cuda_device_count())
    except Exception:
        return 0


def resolve_device(configured: str) -> str:
    """``auto`` -> cuda when a device is listed, otherwise cpu."""
    if configured == "cpu":
        return "cpu"
    if configured == "cuda":
        return "cuda"
    return "cuda" if cuda_device_count() > 0 else "cpu"


def resolve_compute_type(configured: str, device: str) -> str:
    if configured != "auto":
        return configured
    return "float16" if device == "cuda" else "int8"


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """Exactly what is loaded; also the cache key."""

    model: str
    device: str
    compute_type: str
    download_root: str | None
    local_files_only: bool
    cpu_threads: int
    num_workers: int


@dataclass(frozen=True, slots=True)
class LoadedModel:
    model: Any
    spec: ModelSpec
    warnings: tuple[str, ...] = ()


ModelFactory = Callable[[ModelSpec], Any]


def _default_factory(spec: ModelSpec) -> Any:
    # Imported here so importing the app never imports CTranslate2.
    from faster_whisper import WhisperModel

    return WhisperModel(
        spec.model,
        device=spec.device,
        compute_type=spec.compute_type,
        download_root=spec.download_root,
        local_files_only=spec.local_files_only,
        cpu_threads=spec.cpu_threads,
        num_workers=spec.num_workers,
    )


class WhisperModelRegistry:
    """One lazily-loaded model, shared by every transcription call."""

    def __init__(self, settings: Settings, *, model_factory: ModelFactory | None = None) -> None:
        self._settings = settings
        self._factory = model_factory or _default_factory
        self._lock = threading.RLock()
        self._loaded: LoadedModel | None = None
        self._force_cpu = False
        self.load_count = 0

    @property
    def is_loaded(self) -> bool:
        with self._lock:
            return self._loaded is not None

    @property
    def loaded_spec(self) -> ModelSpec | None:
        with self._lock:
            return self._loaded.spec if self._loaded else None

    def spec(self) -> ModelSpec:
        """Resolve the spec for the configured (or forced) device."""
        settings = self._settings
        device = resolve_device(settings.asr_device)
        if self._force_cpu:
            device = "cpu"
        return ModelSpec(
            model=settings.asr_model,
            device=device,
            compute_type=resolve_compute_type(settings.asr_compute_type, device),
            download_root=str(settings.models_dir),
            local_files_only=settings.asr_local_files_only,
            cpu_threads=settings.asr_cpu_threads,
            num_workers=settings.asr_num_workers,
        )

    def load(self) -> LoadedModel:
        """Return the cached model, loading (and possibly downloading) on demand."""
        spec = self.spec()
        with self._lock:
            if self._loaded is not None and self._loaded.spec == spec:
                return self._loaded
            if self._loaded is not None:
                self._loaded = None

            Path(spec.download_root or ".").mkdir(parents=True, exist_ok=True)
            _log.info(
                "asr.model_loading",
                model=spec.model,
                device=spec.device,
                compute_type=spec.compute_type,
                download_root=spec.download_root,
                local_files_only=spec.local_files_only,
            )
            try:
                model = self._factory(spec)
            except Exception as exc:
                _log.error(
                    "asr.model_load_failed",
                    model=spec.model,
                    device=spec.device,
                    error=f"{type(exc).__name__}: {exc}",
                )
                raise ModelUnavailableError(
                    f"Could not load Whisper model {spec.model!r} on {spec.device} "
                    f"({spec.compute_type}): {type(exc).__name__}: {exc}. "
                    "Set SAMCI_ASR_LOCAL_FILES_ONLY=false to allow the download, or "
                    "point SAMCI_MODEL_CACHE_DIR at an existing cache."
                ) from exc

            self.load_count += 1
            self._loaded = LoadedModel(model=model, spec=spec)
            return self._loaded

    def use_cpu_fallback(self, reason: str) -> LoadedModel:
        """Drop the unusable CUDA model and load the CPU one instead."""
        with self._lock:
            _log.warning("asr.cuda_fallback", reason=reason)
            self._force_cpu = True
            self._loaded = None
            loaded = self.load()
            warning = (
                "CUDA was listed but unusable "
                f"({reason}); transcription fell back to CPU with compute_type="
                f"{loaded.spec.compute_type}."
            )
            self._loaded = replace(loaded, warnings=(*loaded.warnings, warning))
            return self._loaded

    def unload(self) -> None:
        """Release the model (useful to bound memory before diarization)."""
        with self._lock:
            self._loaded = None

    def reset(self) -> None:
        """Forget the model and any CPU fallback decision (used by tests)."""
        with self._lock:
            self._loaded = None
            self._force_cpu = False
            self.load_count = 0
