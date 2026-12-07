"""Diarization stage boundary.

Diarization turns audio into ``SpeakerInterval`` turns that the alignment stage
uses to attribute ASR segments. The pipeline depends on this protocol, not on a
model, so the stage can be swapped without touching the workflow.

Two backends are available:

* :class:`UnconfiguredDiarizer` (``none``) returns no intervals and a warning,
  which alignment reports as "unassigned" rather than inventing speakers.
* :class:`PyannoteDiarizer` (``pyannote``) runs a pretrained pyannote.audio
  pipeline. It needs ``SAMCI_HF_TOKEN`` and accepted model terms on Hugging
  Face; without a token :func:`resolve_diarizer` fails loudly instead of
  silently degrading.

pyannote.audio 4.x loads the legacy ``speaker-diarization-3.1`` configuration
through a newer gated repository (``community-1``) that supplies PLDA weights,
even though the 3.1 graph clusters with agglomerative clustering and never uses
PLDA. When that repository is not accessible for the configured token, the
diarizer falls back to the same 3.1 graph with an unusable PLDA placeholder, so
speaker attribution keeps working with the segmentation/embedding models the
account already accepted. Granting access to ``community-1`` removes the 3.1
deprecation path entirely.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.core.config import Settings
from app.core.errors import ConfigurationError
from app.domain.speakers import SpeakerInterval

NO_BACKEND_WARNING = (
    "No diarization backend is configured; speaker attribution is unavailable "
    "for this meeting."
)


@dataclass(frozen=True, slots=True)
class DiarizationResult:
    """Diarization turns plus the backend that produced them."""

    intervals: tuple[SpeakerInterval, ...]
    backend: str
    warnings: tuple[str, ...] = ()


class Diarizer(Protocol):
    def diarize(self, audio_path: Path) -> DiarizationResult: ...


class UnconfiguredDiarizer:
    """Explicit "unavailable" backend: no speakers are invented."""

    backend = "none"

    def diarize(self, audio_path: Path) -> DiarizationResult:
        return DiarizationResult(
            intervals=(),
            backend=self.backend,
            warnings=(NO_BACKEND_WARNING,),
        )


#: Repository that pyannote.audio 4.x uses for the PLDA weights of the legacy
#: ``speaker-diarization-3.1`` pipeline. Gated and only needed by VBx clustering.
PLDA_REPOSITORY = "pyannote/speaker-diarization-community-1"


class PyannoteDiarizer:
    """Run a pretrained pyannote.audio speaker-diarization pipeline.

    The model is loaded lazily (first transcription), never at application
    start, so importing the API does not pull torch into the request process.
    ``pipeline`` is injectable for tests; production callers leave it unset.
    """

    backend = "pyannote"

    def __init__(
        self,
        *,
        model: str,
        token: str | None = None,
        pipeline: Any | None = None,
    ) -> None:
        self._model = model
        self._token = token
        self._pipeline = pipeline

    @property
    def model(self) -> str:
        return self._model

    def _pipeline_or_load(self) -> Any:
        if self._pipeline is None:
            try:
                from pyannote.audio import Pipeline
            except ImportError as exc:  # pragma: no cover - dependency guard
                raise ConfigurationError(
                    "pyannote.audio is not installed; install requirements-ml.txt."
                ) from exc
            self._pipeline = self._load(Pipeline)
        return self._pipeline

    def _load(self, pipeline_cls: Any) -> Any:
        """Load the pipeline, tolerating a gated PLDA repository.

        pyannote.audio 4.x resolves the 3.1 configuration to ``community-1`` for
        its PLDA weights. That repository is gated separately from the
        segmentation and embedding models, so an account can hold every model the
        3.1 graph actually runs while still being refused the PLDA file.
        """
        try:
            return pipeline_cls.from_pretrained(self._model, token=self._token)
        except Exception as exc:  # noqa: BLE001 - re-raised below when unrelated
            if not _is_gated_repo_error(exc):
                raise
            return pipeline_cls.from_pretrained(
                self._config_with_placeholder_plda(), token=self._token
            )

    def _config_with_placeholder_plda(self) -> dict[str, Any]:
        """The model's own configuration, with the gated PLDA slot stubbed.

        The configuration file is used as published (segmentation, embedding,
        clustering threshold), so a model update keeps working; only the PLDA
        entry is replaced.
        """
        try:
            import yaml
            from huggingface_hub import hf_hub_download
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise ConfigurationError(
                "yaml and huggingface_hub are required to load the diarization model."
            ) from exc

        config_path = hf_hub_download(
            self._model, "config.yaml", token=self._token
        )
        with open(config_path, encoding="utf-8") as handle:
            config = yaml.safe_load(handle)

        # ``version`` becomes a dependency pin on pyannote.audio 3.x, which would
        # reject the installed 4.x release for a graph it still runs unchanged.
        config.pop("version", None)
        config.pop("dependencies", None)

        params = config.setdefault("pipeline", {}).setdefault("params", {})
        clustering = str(params.get("clustering") or "")
        if clustering.startswith("VBx"):
            raise ConfigurationError(
                f"{self._model} clusters with {clustering}, which needs the PLDA "
                f"weights published in {PLDA_REPOSITORY}. Accept that model's terms "
                "with the account that owns SAMCI_HF_TOKEN."
            )
        params["plda"] = _placeholder_plda()
        return config

    @staticmethod
    def _audio_input(audio_path: Path) -> dict[str, Any]:
        """Decode the (already preprocessed) WAV into pyannote's waveform dict.

        pyannote.audio 4.x decodes files with torchcodec, which needs FFmpeg
        shared libraries that do not load on every Windows installation. Passing
        the waveform directly keeps diarization independent of that stack; the
        pipeline always receives the 16 kHz mono WAV written by preprocessing.
        """
        try:
            import numpy as np
            import soundfile as sf
            import torch
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise ConfigurationError(
                "soundfile and torch are required for diarization."
            ) from exc

        samples, sample_rate = sf.read(
            str(audio_path), dtype="float32", always_2d=True
        )
        mono = np.ascontiguousarray(samples.mean(axis=1, keepdims=True).T)
        return {
            "waveform": torch.from_numpy(mono),
            "sample_rate": int(sample_rate),
            "uri": audio_path.stem,
        }

    def diarize(self, audio_path: Path) -> DiarizationResult:
        pipeline = self._pipeline_or_load()
        # pyannote.audio 3.x returns an Annotation; 4.x returns a DiarizeOutput
        # wrapper whose ``speaker_diarization`` attribute is the Annotation.
        output = pipeline(self._audio_input(audio_path))
        annotation = getattr(output, "speaker_diarization", output)
        intervals = tuple(
            SpeakerInterval(
                start_time=float(segment.start),
                end_time=float(segment.end),
                speaker=str(label),
            )
            for segment, _track, label in annotation.itertracks(yield_label=True)
        )
        warnings: tuple[str, ...] = ()
        if not intervals:
            warnings = ("Pyannote returned no speaker intervals for this recording.",)
        return DiarizationResult(
            intervals=intervals,
            backend=self.backend,
            warnings=warnings,
        )


def _is_gated_repo_error(exc: BaseException) -> bool:
    """True when ``exc`` is huggingface_hub refusing a gated repository."""
    try:
        from huggingface_hub.errors import GatedRepoError
    except ImportError:  # pragma: no cover - dependency guard
        return False
    return isinstance(exc, GatedRepoError)


def _placeholder_plda() -> Any:
    """A PLDA stand-in for configurations that never call it.

    ``SpeakerDiarization.__init__`` loads PLDA unconditionally, but the 3.1 graph
    clusters with agglomerative clustering and never touches it. Any attempt to
    actually use it raises, so a configuration switch to VBx clustering fails
    with an explanation instead of silently producing wrong speakers.
    """
    try:
        from pyannote.audio.core.plda import PLDA
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise ConfigurationError(
            "pyannote.audio is not installed; install requirements-ml.txt."
        ) from exc

    class _UnusedPLDA(PLDA):  # type: ignore[misc]
        """PLDA placeholder that refuses to transform embeddings."""

        def __init__(self) -> None:  # noqa: D107 - no weights to load
            self.lda_dimension = 128
            self._xvec_tf = None
            self._plda_tf = None
            self._plda_psi = None

        def __call__(self, embeddings: Any) -> Any:
            raise ConfigurationError(
                "This diarization pipeline requires the PLDA weights published in "
                f"{PLDA_REPOSITORY}. Accept that model's terms for the account that "
                "owns SAMCI_HF_TOKEN."
            )

    return _UnusedPLDA()


def resolve_diarizer(settings: Settings) -> Diarizer:
    """Return the configured diarizer.

    ``pyannote`` requires a Hugging Face token (the model is gated); a missing
    token is a configuration error, not a silent fallback to ``none``.
    """
    if settings.diarization_backend == "pyannote":
        token = (settings.hf_token or "").strip() or None
        if token is None:
            raise ConfigurationError(
                "SAMCI_DIARIZATION_BACKEND=pyannote requires SAMCI_HF_TOKEN. "
                "Create a token at https://huggingface.co/settings/tokens and "
                "accept the pyannote model terms first."
            )
        return PyannoteDiarizer(model=settings.pyannote_model, token=token)
    return UnconfiguredDiarizer()
