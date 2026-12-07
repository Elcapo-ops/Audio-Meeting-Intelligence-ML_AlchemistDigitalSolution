"""Optional DistilBERT intent classifier (fine-tuned transformer backend).

This backend is *not* the default: the TF-IDF + logistic regression pipeline
in :mod:`app.ml.intent_model` is. The transformer exists because meeting
sentences carry intent in syntax ("can you send this?") that a bag of
n-grams cannot represent.

``transformers`` and ``torch`` are imported lazily, inside the functions that
need them, so the application starts (and the tests run) on a machine where the
transformer stack is not installed. When it is missing, every entry point
raises :class:`IntentTransformerUnavailableError` with an actionable message.

Artifacts of a transformer version::

    <model_root>/<version>/transformer/   # HF save_pretrained output
    <model_root>/<version>/metadata.json
"""

from __future__ import annotations

import json
import os
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import structlog

from app.domain.intent import CLASS_DEFINITIONS, LABEL_ORDER, IntentLabel
from app.ml.intent_dataset import IntentExample, class_distribution

_log = structlog.get_logger("app.ml.intent_transformer")

BACKEND_DISTILBERT = "distilbert"

DEFAULT_BASE_MODEL = "distilbert-base-uncased"
TRANSFORMER_DIRNAME = "transformer"


class IntentTransformerUnavailableError(Exception):
    """The optional transformer stack is not installed or not usable."""


class IntentTransformerTrainingError(Exception):
    """Fine-tuning the transformer failed."""


@dataclass(frozen=True, slots=True)
class IntentTransformerConfig:
    """Hyper-parameters of the fine-tuning run."""

    base_model: str = DEFAULT_BASE_MODEL
    learning_rate: float = 5e-5
    epochs: int = 3
    batch_size: int = 16
    max_length: int = 128
    warmup_ratio: float = 0.1
    weight_decay: float = 0.01
    seed: int = 42
    #: Exponent on the inverse-frequency class weights (0 = unweighted,
    #: 1 = fully balanced). Values above 1 push the loss further towards the
    #: rare ACTION_ITEM / KEY_DECISION classes.
    class_weight_power: float = 1.0
    #: Label smoothing applied to the weighted cross-entropy loss.
    label_smoothing: float = 0.0
    #: Extra multipliers on individual class weights, e.g.
    #: ``{"KEY_DECISION": 2.0}`` to push the rarest class harder.
    extra_class_weights: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "base_model": self.base_model,
            "learning_rate": self.learning_rate,
            "epochs": self.epochs,
            "batch_size": self.batch_size,
            "max_length": self.max_length,
            "warmup_ratio": self.warmup_ratio,
            "weight_decay": self.weight_decay,
            "seed": self.seed,
            "class_weight_power": self.class_weight_power,
            "label_smoothing": self.label_smoothing,
            "extra_class_weights": dict(self.extra_class_weights),
        }


@dataclass(frozen=True, slots=True)
class DistilBertIntentPredictor:
    """A fine-tuned DistilBERT ready for inference."""

    model: Any
    tokenizer: Any
    model_version: str
    metadata: dict[str, Any]

    def predict(self, texts: Sequence[str]) -> list[tuple[str, float, dict[str, float]]]:
        """Return ``(label, confidence, probabilities)`` for every text."""
        if not texts:
            return []
        import torch

        encoded = self.tokenizer(
            list(texts),
            padding=True,
            truncation=True,
            max_length=int(self.metadata.get("config", {}).get("max_length", 128)),
            return_tensors="pt",
        )
        self.model.eval()
        with torch.no_grad():
            logits = self.model(**encoded).logits
            probabilities = torch.softmax(logits, dim=-1)

        results: list[tuple[str, float, dict[str, float]]] = []
        for row in probabilities:
            scores = {
                label: float(row[index]) for index, label in enumerate(LABEL_ORDER)
            }
            best = max(scores, key=lambda label: scores[label])
            results.append((best, scores[best], scores))
        return results


def is_transformer_available() -> bool:
    """True when ``transformers`` and ``torch`` can be imported."""
    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401
    except Exception:
        return False
    return True


def _require_transformer_stack() -> tuple[Any, Any]:
    try:
        import torch
        import transformers
    except Exception as exc:  # pragma: no cover - depends on the machine
        raise IntentTransformerUnavailableError(
            "The optional DistilBERT backend needs 'transformers' and 'torch'. "
            "Install them with: python -m pip install -r requirements-ml.txt "
            f"(import failed: {type(exc).__name__}: {exc}). "
            "The default TF-IDF backend does not need them."
        ) from exc
    return torch, transformers


def class_weights(
    labels: Sequence[str],
    power: float,
    extra_weights: dict[str, float] | None = None,
) -> Any:
    """Inverse-frequency class weights, damped by ``power``.

    ``power=0`` returns ones (plain cross-entropy), ``power=1`` is the fully
    balanced weighting and larger values amplify the rare classes further.
    """
    import torch

    counts = Counter(labels)
    total = len(labels)
    classes = len(LABEL_ORDER)
    values = [
        (total / (classes * counts[label])) ** power if counts[label] else 0.0
        for label in LABEL_ORDER
    ]
    for label, multiplier in (extra_weights or {}).items():
        if label not in LABEL_ORDER:
            raise ValueError(f"unknown intent label in extra class weights: {label}")
        if multiplier <= 0:
            raise ValueError(f"extra class weight for {label} must be positive")
        values[LABEL_ORDER.index(label)] *= float(multiplier)
    return torch.tensor(values, dtype=torch.float)


def train_distilbert_classifier(
    train_examples: Sequence[IntentExample],
    evaluation_examples: Sequence[IntentExample],
    *,
    model_version: str,
    config: IntentTransformerConfig | None = None,
    output_directory: Path | str | None = None,
) -> tuple[DistilBertIntentPredictor, dict[str, Any]]:
    """Fine-tune DistilBERT on the labelled intent dataset.

    A plain PyTorch loop is used on purpose: it keeps the optional backend
    dependency-free apart from ``transformers``/``torch`` (no ``datasets`` or
    ``accelerate`` requirement).
    """
    torch, transformers = _require_transformer_stack()
    config = config or IntentTransformerConfig()

    if not train_examples:
        raise IntentTransformerTrainingError("training set is empty")

    label_to_id = {label: index for index, label in enumerate(LABEL_ORDER)}
    tokenizer = transformers.AutoTokenizer.from_pretrained(config.base_model)
    model = transformers.AutoModelForSequenceClassification.from_pretrained(
        config.base_model,
        num_labels=len(LABEL_ORDER),
        id2label={index: label for index, label in enumerate(LABEL_ORDER)},
        label2id=label_to_id,
    )

    torch.manual_seed(config.seed)
    optimizer = torch.optim.AdamW(
        model.parameters(), lr=config.learning_rate, weight_decay=config.weight_decay
    )

    def encode(examples: Sequence[IntentExample]) -> dict[str, Any]:
        encoded = tokenizer(
            [example.text for example in examples],
            padding=True,
            truncation=True,
            max_length=config.max_length,
            return_tensors="pt",
        )
        return encoded

    weights = class_weights(
        [example.label.value for example in train_examples],
        config.class_weight_power,
        config.extra_class_weights,
    )

    model.train()
    for epoch in range(config.epochs):
        total_loss = 0.0
        batches = 0
        indices = torch.randperm(len(train_examples)).tolist()
        for start in range(0, len(indices), config.batch_size):
            chunk = indices[start : start + config.batch_size]
            batch_examples = [train_examples[index] for index in chunk]
            batch = encode(batch_examples)
            targets = torch.tensor(
                [label_to_id[example.label.value] for example in batch_examples],
                dtype=torch.long,
            )
            optimizer.zero_grad()
            logits = model(**batch).logits
            loss = torch.nn.functional.cross_entropy(
                logits,
                targets,
                weight=weights,
                label_smoothing=config.label_smoothing,
            )
            loss.backward()
            optimizer.step()
            total_loss += float(loss.item())
            batches += 1
        _log.info(
            "intent.transformer_epoch",
            epoch=epoch + 1,
            epochs=config.epochs,
            loss=round(total_loss / batches, 6) if batches else None,
        )

    predictor = DistilBertIntentPredictor(
        model=model,
        tokenizer=tokenizer,
        model_version=model_version,
        metadata={
            "model_version": model_version,
            "backend": BACKEND_DISTILBERT,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "labels": list(LABEL_ORDER),
            "class_definitions": dict(CLASS_DEFINITIONS),
            "config": config.to_dict(),
            "training": {
                "sample_count": len(train_examples),
                "class_distribution": class_distribution(train_examples),
                "meeting_count": len({example.meeting_id for example in train_examples}),
            },
        },
    )

    evaluation = evaluate_transformer(predictor, evaluation_examples)

    if output_directory is not None:
        save_transformer_artifacts(
            predictor,
            output_directory,
            evaluation=evaluation,
        )

    return predictor, evaluation


def evaluate_transformer(
    predictor: DistilBertIntentPredictor,
    examples: Sequence[IntentExample],
) -> dict[str, Any]:
    """Per-class metrics for the transformer predictions."""
    from app.ml.intent_model import evaluate_predictions

    if not examples:
        return {"sample_count": 0, "per_class": {}, "macro_avg": {}, "weighted_avg": {}}

    predictions = predictor.predict([example.text for example in examples])
    y_true = [example.label.value for example in examples]
    y_pred = [label for label, _confidence, _scores in predictions]
    evaluation = evaluate_predictions(y_true, y_pred)
    evaluation["mean_confidence"] = round(
        sum(confidence for _label, confidence, _scores in predictions) / len(predictions),
        4,
    )
    return evaluation


def save_transformer_artifacts(
    predictor: DistilBertIntentPredictor,
    directory: Path | str,
    *,
    evaluation: dict[str, Any] | None = None,
) -> dict[str, Path]:
    """Save the fine-tuned transformer, its metadata and the evaluation report."""
    from app.ml.intent_model import (
        EVALUATION_JSON_FILENAME,
        EVALUATION_MD_FILENAME,
        METADATA_FILENAME,
        render_evaluation_report,
    )

    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    transformer_dir = target / TRANSFORMER_DIRNAME
    transformer_dir.mkdir(parents=True, exist_ok=True)

    predictor.model.save_pretrained(transformer_dir)
    predictor.tokenizer.save_pretrained(transformer_dir)

    metadata = dict(predictor.metadata)
    metadata["transformer_directory"] = TRANSFORMER_DIRNAME
    metadata_path = target / METADATA_FILENAME
    metadata_path.write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )

    evaluation_payload = evaluation or {}
    (target / EVALUATION_JSON_FILENAME).write_text(
        json.dumps(evaluation_payload, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )
    (target / EVALUATION_MD_FILENAME).write_text(
        render_evaluation_report(evaluation_payload, metadata), encoding="utf-8"
    )

    return {
        "transformer": transformer_dir,
        "metadata": metadata_path,
        "evaluation_json": target / EVALUATION_JSON_FILENAME,
        "evaluation_markdown": target / EVALUATION_MD_FILENAME,
    }


def load_transformer_artifacts(directory: Path | str) -> DistilBertIntentPredictor:
    """Load a saved DistilBERT intent model."""
    from app.ml.intent_model import METADATA_FILENAME

    _torch, transformers = _require_transformer_stack()

    source = Path(directory)
    metadata_path = source / METADATA_FILENAME
    if not metadata_path.is_file():
        raise IntentTransformerUnavailableError(
            f"intent model metadata missing at {metadata_path}"
        )
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))

    transformer_dir = source / metadata.get("transformer_directory", TRANSFORMER_DIRNAME)
    if not transformer_dir.is_dir():
        raise IntentTransformerUnavailableError(
            f"transformer weights missing at {transformer_dir}"
        )

    tokenizer = transformers.AutoTokenizer.from_pretrained(transformer_dir)
    model = transformers.AutoModelForSequenceClassification.from_pretrained(transformer_dir)
    return DistilBertIntentPredictor(
        model=model,
        tokenizer=tokenizer,
        model_version=str(metadata.get("model_version", "unknown")),
        metadata=metadata,
    )


def remove_partial_artifacts(directory: Path | str) -> None:
    """Remove ``*.part`` leftovers from an interrupted save."""
    for path in Path(directory).glob("*.part"):
        try:
            os.remove(path)
        except OSError:  # pragma: no cover - best effort cleanup
            pass


__all__ = [
    "BACKEND_DISTILBERT",
    "DEFAULT_BASE_MODEL",
    "DistilBertIntentPredictor",
    "IntentTransformerConfig",
    "IntentTransformerTrainingError",
    "IntentTransformerUnavailableError",
    "class_weights",
    "evaluate_transformer",
    "is_transformer_available",
    "load_transformer_artifacts",
    "remove_partial_artifacts",
    "save_transformer_artifacts",
    "train_distilbert_classifier",
]
