"""Sentence-level meeting intent classification domain model.

Four labels are supported, with the definitions used for annotation and for
the documentation shipped with the dataset:

``ACTION_ITEM``
    A commitment, an assignment or a responsibility: somebody takes on, or is
    given, a concrete task.
``KEY_DECISION``
    A decision or agreement that has actually been made (not a proposal that
    is still under discussion).
``QUESTION_BLOCKER``
    A question, an obstacle, a risk or an issue that is not resolved yet.
``GENERAL_DISCUSSION``
    Ordinary conversational content: opinions, background, chit-chat and
    anything that carries no task, decision or open problem.

The label is produced by a trained model. The intent service promotes an
explicit decision verb to ``KEY_DECISION`` only when the model already gives
that class real probability mass (see ``app.services.intent.DECISION_CUE``);
this module only defines the vocabulary, the per-segment annotation and the
serialisation format.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from app.domain.serialization import to_jsonable

INTENT_SCHEMA_VERSION = 1


class IntentLabel(str, Enum):
    """The four supported intent classes."""

    ACTION_ITEM = "ACTION_ITEM"
    KEY_DECISION = "KEY_DECISION"
    QUESTION_BLOCKER = "QUESTION_BLOCKER"
    GENERAL_DISCUSSION = "GENERAL_DISCUSSION"

    @classmethod
    def parse(cls, value: str | IntentLabel) -> IntentLabel:
        """Parse a label from JSON/CSV-ish text.

        Accepts ``"ACTION_ITEM"``, ``"action_item"``, ``"Action Item"`` and
        ``"action-item"``. Unknown values raise ``ValueError`` instead of
        silently becoming a class the model was never trained on.
        """
        if isinstance(value, cls):
            return value
        key = str(value).strip().upper().replace("-", "_").replace(" ", "_")
        for label in cls:
            if label.value == key:
                return label
        raise ValueError(
            f"Unknown intent label {value!r}; expected one of "
            f"{', '.join(label.value for label in cls)}"
        )

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.value


#: Transparent class definitions, mirrored in the dataset README and in the
#: metadata of every trained model.
CLASS_DEFINITIONS: dict[str, str] = {
    IntentLabel.ACTION_ITEM.value: (
        "Task commitment, assignment or responsibility: a person takes on or "
        "is given a concrete task (e.g. 'I will send the report tomorrow')."
    ),
    IntentLabel.KEY_DECISION.value: (
        "A confirmed decision or agreement that has been made (e.g. 'We agreed "
        "to go with the second option')."
    ),
    IntentLabel.QUESTION_BLOCKER.value: (
        "A question, obstacle, risk or unresolved issue (e.g. 'Who owns the "
        "migration, and can we finish before Friday?')."
    ),
    IntentLabel.GENERAL_DISCUSSION.value: (
        "Ordinary conversational content without a task, a settled decision or "
        "an open problem (e.g. 'The weather has been awful this week')."
    ),
}

#: Fixed label order used for every confusion matrix and report.
LABEL_ORDER: tuple[str, ...] = tuple(CLASS_DEFINITIONS)


@dataclass(frozen=True, slots=True)
class IntentClassification:
    """One model prediction for one piece of text."""

    label: IntentLabel
    confidence: float
    model_version: str
    probabilities: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "intent_label": self.label.value,
            "intent_confidence": round(float(self.confidence), 4),
            "model_version": self.model_version,
            "probabilities": {
                key: round(float(value), 4) for key, value in self.probabilities.items()
            },
        }


@dataclass(frozen=True, slots=True)
class IntentAnnotatedSegment:
    """A transcript segment with its intent prediction attached.

    The original segment payload is preserved verbatim (ASR text, timestamps,
    speaker attribution when present) and the three intent fields are added:

    * ``intent_label``
    * ``intent_confidence``
    * ``model_version``
    """

    segment: Any
    classification: IntentClassification

    @property
    def intent_label(self) -> str:
        return self.classification.label.value

    @property
    def intent_confidence(self) -> float:
        return self.classification.confidence

    @property
    def model_version(self) -> str:
        return self.classification.model_version

    def to_dict(self) -> dict[str, Any]:
        payload = dict(self.segment.to_dict())
        payload.update(self.classification.to_dict())
        return to_jsonable(payload)


@dataclass(frozen=True, slots=True)
class IntentMetrics:
    """Inference counters for one annotated transcript."""

    segment_count: int
    classified_count: int
    model_version: str
    inference_time_s: float
    label_counts: dict[str, int] = field(default_factory=dict)
    mean_confidence: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "segment_count": self.segment_count,
            "classified_count": self.classified_count,
            "model_version": self.model_version,
            "inference_time_s": round(self.inference_time_s, 4),
            "label_counts": dict(self.label_counts),
            "mean_confidence": (
                round(self.mean_confidence, 4) if self.mean_confidence is not None else None
            ),
        }
