"""Sentence-level intent inference service.

The service takes transcript segments (ASR segments or speaker-aligned
segments) and stamps three fields on every one of them:

* ``intent_label`` - one of the four supported classes;
* ``intent_confidence`` - the probability of that class, 0..1;
* ``model_version`` - the version of the model that produced the prediction.

The label is the model's argmax with one measured exception: a sentence that
uses an explicit decision verb (``DECISION_CUE``, e.g. "we decided to ...") is
promoted to ``KEY_DECISION`` when the model already gives that class at least
``DECISION_CUE_FLOOR`` probability. AMI's decision labels are mostly bare
agreements ("that's fine"), so the trained model under-ranks the explicit form;
the promotion raised decision F1 on the grouped CV (0.250 -> 0.318) and on the
held-out test split (0.000 -> 0.333) without losing precision or action F1.
Set ``SAMCI_INTENT_DECISION_CUES=false`` to disable it. The only other
text-based rule is the empty-segment fallback (a blank segment has no content
to classify and is reported as ``GENERAL_DISCUSSION`` with confidence 0.0,
still carrying the model version).

The model is loaded lazily and cached, so importing this module never pulls
scikit-learn into the process and the application still boots when no intent
model has been trained yet.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import structlog

from app.core.config import Settings, get_settings
from app.domain.intent import (
    IntentAnnotatedSegment,
    IntentClassification,
    IntentLabel,
    IntentMetrics,
)
from app.ml.intent_dataset import IntentExample
from app.ml.intent_model import (
    BACKEND_TFIDF_LOGREG,
    IntentModelError,
    load_intent_artifacts,
)

_log = structlog.get_logger("app.services.intent")

#: Blank segments have no content to classify.
BLANK_SEGMENT_LABEL = IntentLabel.GENERAL_DISCUSSION
BLANK_SEGMENT_CONFIDENCE = 0.0

#: Explicit decision statements ("we decided to ...", "we are deciding now").
#: AMI labels decisions as bare agreements, so the trained model gives the
#: explicit form real probability mass without ever ranking it first.
DECISION_CUE = re.compile(r"\bDECID\w*", re.IGNORECASE)
#: "we haven't decided yet" is an open question, not a decision.
DECISION_CUE_NEGATION = re.compile(
    r"\b(NOT|NEVER|HAVEN'?T|DIDN'?T)\s+(YET\s+)?DECID\w*", re.IGNORECASE
)
#: Only promote when the model already gives KEY_DECISION this much mass.
DECISION_CUE_FLOOR = 0.10


class IntentModelNotAvailableError(Exception):
    """No intent model could be loaded for the configured backend/version."""


class IntentInferenceError(Exception):
    """Inference failed after the model was loaded."""


class _LoadedBackend(Protocol):
    model_version: str

    def predict_probabilities(self, texts: Sequence[str]) -> list[dict[str, float]]: ...


@dataclass(frozen=True, slots=True)
class IntentOutcome:
    """Annotated segments plus where they were persisted."""

    recording_id: str
    intent_path: Path
    segments: tuple[IntentAnnotatedSegment, ...]
    metrics: IntentMetrics

    def to_dict(self) -> dict[str, Any]:
        return {
            "recording_id": self.recording_id,
            "intent_path": str(self.intent_path),
            "metrics": self.metrics.to_dict(),
            "segments": [segment.to_dict() for segment in self.segments],
        }


class _SklearnBackend:
    """Adapter that turns the scikit-learn pipeline into probability output."""

    def __init__(self, loaded: Any) -> None:
        self._pipeline = loaded.pipeline
        self.model_version = loaded.model_version
        self.metadata = loaded.metadata

    def predict_probabilities(self, texts: Sequence[str]) -> list[dict[str, float]]:
        if not texts:
            return []
        probabilities = self._pipeline.predict_proba(list(texts))
        classes = list(self._pipeline.classes_)
        results: list[dict[str, float]] = []
        for row in probabilities:
            scores = {str(label): float(value) for label, value in zip(classes, row)}
            results.append(scores)
        return results


class _TransformerBackend:
    """Adapter for the optional DistilBERT backend."""

    def __init__(self, predictor: Any) -> None:
        self._predictor = predictor
        self.model_version = predictor.model_version
        self.metadata = predictor.metadata

    def predict_probabilities(self, texts: Sequence[str]) -> list[dict[str, float]]:
        if not texts:
            return []
        results = self._predictor.predict(list(texts))
        return [scores for _label, _confidence, scores in results]


class _HybridBackend:
    """Adapter for the hybrid backend (TF-IDF blended with the transformer)."""

    def __init__(self, predictor: Any) -> None:
        self._predictor = predictor
        self.model_version = predictor.model_version
        self.metadata = predictor.metadata or {}

    def predict_probabilities(self, texts: Sequence[str]) -> list[dict[str, float]]:
        return self._predictor.predict_probabilities(list(texts))


def resolve_model_directory(settings: Settings) -> Path:
    """Directory that holds the configured model version."""
    return Path(settings.intent_model_root) / settings.intent_model_version


class IntentService:
    """Classifies transcript segments with a trained intent model."""

    def __init__(
        self,
        *,
        model_root: Path | str | None = None,
        model_version: str | None = None,
        backend: str | None = None,
        loader: Callable[[Path, str], _LoadedBackend] | None = None,
        promote_decision_cues: bool = True,
    ) -> None:
        self._model_root = Path(model_root) if model_root is not None else None
        self._model_version = model_version
        self._backend = backend
        self._promote_decision_cues = promote_decision_cues
        self._loader = loader or _default_loader
        self._lock = threading.RLock()
        self._loaded: _LoadedBackend | None = None
        self._loaded_directory: Path | None = None

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> IntentService:
        settings = settings or get_settings()
        return cls(
            model_root=settings.intent_model_root,
            model_version=settings.intent_model_version,
            backend=settings.intent_backend,
            promote_decision_cues=settings.intent_decision_cues,
        )

    # -- model loading -----------------------------------------------------

    @property
    def model_version(self) -> str:
        """Version of the loaded model (falls back to the configured one)."""
        if self._loaded is not None:
            return self._loaded.model_version
        return self._model_version or "unknown"

    @property
    def backend(self) -> str:
        return self._backend or BACKEND_TFIDF_LOGREG

    @property
    def is_loaded(self) -> bool:
        with self._lock:
            return self._loaded is not None

    def model_directory(self) -> Path:
        if self._model_root is None:
            settings = get_settings()
            return Path(settings.intent_model_root) / (
                self._model_version or settings.intent_model_version
            )
        return Path(self._model_root) / (self._model_version or "")

    def load(self) -> _LoadedBackend:
        """Load (once) and cache the configured model version."""
        with self._lock:
            if self._loaded is not None:
                return self._loaded

            directory = self.model_directory()
            backend = self.backend
            _log.info(
                "intent.model_loading",
                backend=backend,
                directory=str(directory),
                model_version=self._model_version,
            )
            try:
                loaded = self._loader(directory, backend)
            except IntentModelNotAvailableError:
                raise
            except IntentModelError as exc:
                raise IntentModelNotAvailableError(str(exc)) from exc
            except Exception as exc:
                raise IntentModelNotAvailableError(
                    f"could not load the intent model from {directory}: "
                    f"{type(exc).__name__}: {exc}"
                ) from exc

            artifact_version = getattr(loaded, "model_version", None)
            if (
                self._model_version
                and artifact_version
                and artifact_version != self._model_version
            ):
                _log.warning(
                    "intent.model_version_mismatch",
                    configured=self._model_version,
                    artifact=artifact_version,
                    directory=str(directory),
                )

            self._loaded = loaded
            self._loaded_directory = directory
            _log.info(
                "intent.model_loaded",
                backend=backend,
                model_version=loaded.model_version,
                directory=str(directory),
            )
            return loaded

    def unload(self) -> None:
        """Drop the cached model (used by tests and to free memory)."""
        with self._lock:
            self._loaded = None
            self._loaded_directory = None

    # -- inference ---------------------------------------------------------

    def classify_texts(self, texts: Sequence[str]) -> list[IntentClassification]:
        """Classify raw sentences; returns one result per input text."""
        if not texts:
            return []
        loaded = self.load()
        model_version = loaded.model_version

        try:
            probabilities = loaded.predict_probabilities(list(texts))
        except Exception as exc:
            raise IntentInferenceError(
                f"intent inference failed: {type(exc).__name__}: {exc}"
            ) from exc

        classifications: list[IntentClassification] = []
        for text, scores in zip(texts, probabilities):
            classifications.append(
                _classification_from_scores(
                    str(text),
                    scores,
                    model_version,
                    promote_decision_cue=self._promote_decision_cues,
                )
            )
        return classifications

    def classify_text(self, text: str) -> IntentClassification:
        return self.classify_texts([text])[0]

    def annotate_segments(
        self, segments: Sequence[Any]
    ) -> tuple[IntentAnnotatedSegment, ...]:
        """Attach ``intent_label``/``intent_confidence``/``model_version``.

        ``segments`` are transcript segments (``TranscriptSegment``) or
        speaker-aligned segments (``AlignedSegment``); their payload is kept
        untouched and only the intent fields are added.
        """
        if not segments:
            return ()

        texts = [str(getattr(segment, "text", "") or "") for segment in segments]
        loaded = self.load()
        model_version = loaded.model_version

        scores_per_text: list[dict[str, float]] = []
        indexable = [index for index, text in enumerate(texts) if text.strip()]
        if indexable:
            try:
                predicted = loaded.predict_probabilities([texts[index] for index in indexable])
            except Exception as exc:
                raise IntentInferenceError(
                    f"intent inference failed: {type(exc).__name__}: {exc}"
                ) from exc
            scores_per_text = [{} for _ in texts]
            for position, index in enumerate(indexable):
                scores_per_text[index] = predicted[position]

        annotated: list[IntentAnnotatedSegment] = []
        for segment, text, scores in zip(segments, texts, scores_per_text):
            if not text.strip():
                classification = IntentClassification(
                    label=BLANK_SEGMENT_LABEL,
                    confidence=BLANK_SEGMENT_CONFIDENCE,
                    model_version=model_version,
                    probabilities={},
                )
            else:
                classification = _classification_from_scores(
                    text,
                    scores,
                    model_version,
                    promote_decision_cue=self._promote_decision_cues,
                )
            annotated.append(
                IntentAnnotatedSegment(segment=segment, classification=classification)
            )
        return tuple(annotated)

    def annotate_transcript(
        self, segments: Sequence[Any]
    ) -> tuple[tuple[IntentAnnotatedSegment, ...], IntentMetrics]:
        """Annotate segments and report measured inference metrics."""
        started = time.perf_counter()
        annotated = self.annotate_segments(segments)
        elapsed = time.perf_counter() - started

        label_counts = {label.value: 0 for label in IntentLabel}
        confidences: list[float] = []
        for item in annotated:
            label_counts[item.intent_label] += 1
            confidences.append(item.intent_confidence)

        metrics = IntentMetrics(
            segment_count=len(segments),
            classified_count=len(annotated),
            model_version=annotated[0].model_version if annotated else self.model_version,
            inference_time_s=elapsed,
            label_counts=label_counts,
            mean_confidence=(
                sum(confidences) / len(confidences) if confidences else None
            ),
        )
        _log.info(
            "intent.annotated",
            segments=len(annotated),
            model_version=metrics.model_version,
            label_counts=label_counts,
            inference_time_s=round(elapsed, 4),
        )
        return annotated, metrics


def _has_explicit_decision(text: str) -> bool:
    """True when the sentence names a decision verb and does not negate it."""
    return bool(DECISION_CUE.search(text)) and not DECISION_CUE_NEGATION.search(text)


def _classification_from_scores(
    text: str,
    scores: dict[str, float],
    model_version: str,
    promote_decision_cue: bool = True,
) -> IntentClassification:
    if not scores:
        return IntentClassification(
            label=BLANK_SEGMENT_LABEL,
            confidence=BLANK_SEGMENT_CONFIDENCE,
            model_version=model_version,
            probabilities={},
        )
    best_label = max(scores, key=lambda label: scores[label])
    decision = IntentLabel.KEY_DECISION.value
    if (
        promote_decision_cue
        and best_label != decision
        and float(scores.get(decision, 0.0)) >= DECISION_CUE_FLOOR
        and _has_explicit_decision(text)
    ):
        best_label = decision
    label = IntentLabel.parse(best_label)
    return IntentClassification(
        label=label,
        confidence=round(float(scores[best_label]), 4),
        model_version=model_version,
        probabilities={key: round(float(value), 4) for key, value in scores.items()},
    )


def _default_loader(directory: Path, backend: str) -> _LoadedBackend:
    """Load an artifact of the requested backend from ``directory``."""
    if backend == BACKEND_TFIDF_LOGREG:
        return _SklearnBackend(load_intent_artifacts(directory))
    if backend == "distilbert":
        from app.ml.intent_transformer import (
            IntentTransformerUnavailableError,
            load_transformer_artifacts,
        )

        try:
            return _TransformerBackend(load_transformer_artifacts(directory))
        except IntentTransformerUnavailableError:
            raise
    if backend == "hybrid":
        from app.ml.intent_hybrid import load_hybrid_artifacts

        return _HybridBackend(load_hybrid_artifacts(directory))
    raise IntentModelNotAvailableError(
        f"unknown intent backend {backend!r}; expected 'tfidf_logreg', 'distilbert' "
        "or 'hybrid'"
    )


def examples_from_annotated(
    annotated: Sequence[IntentAnnotatedSegment],
) -> list[IntentExample]:
    """Helper for tests/experiments: turn annotations into dataset rows."""
    return [
        IntentExample(
            text=str(segment.segment.text),
            label=segment.classification.label,
            meeting_id="annotated",
            source="prediction",
        )
        for segment in annotated
    ]


__all__ = [
    "IntentInferenceError",
    "IntentModelNotAvailableError",
    "IntentOutcome",
    "IntentService",
    "resolve_model_directory",
]
