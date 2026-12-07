"""Hybrid intent classifier: TF-IDF + logistic regression blended with DistilBERT.

The two models fail in opposite directions on this dataset. The TF-IDF
pipeline keeps the majority class (`GENERAL_DISCUSSION`) sharp but misses most
`ACTION_ITEM` / `KEY_DECISION` sentences, while the class-weighted transformer
recovers a large share of those rare sentences but bleeds into the majority
class. The hybrid averages their class probabilities, which keeps the
majority class while restoring the minority recall.

Artifacts of a hybrid version::

    <model_root>/<version>/model.joblib        # TF-IDF pipeline
    <model_root>/<version>/transformer/         # fine-tuned DistilBERT
    <model_root>/<version>/metadata.json
    <model_root>/<version>/evaluation_report.{json,md}
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import joblib

from app.domain.intent import CLASS_DEFINITIONS, LABEL_ORDER
from app.ml.intent_model import (
    EVALUATION_JSON_FILENAME,
    EVALUATION_MD_FILENAME,
    METADATA_FILENAME,
    MODEL_FILENAME,
    IntentModelError,
    render_evaluation_report,
)

BACKEND_HYBRID = "hybrid"

#: Weight of the transformer in the probability average (0 = TF-IDF only).
DEFAULT_TRANSFORMER_WEIGHT = 0.5


@dataclass(frozen=True, slots=True)
class HybridIntentPredictor:
    """Blends the TF-IDF pipeline with the fine-tuned transformer."""

    pipeline: Any
    transformer: Any
    transformer_weight: float = DEFAULT_TRANSFORMER_WEIGHT
    model_version: str = "unknown"
    metadata: dict[str, Any] | None = None

    def predict_probabilities(self, texts: Sequence[str]) -> list[dict[str, float]]:
        """Average class probabilities of both models for every text."""
        if not texts:
            return []
        items = [str(text) for text in texts]

        matrix = self.pipeline.predict_proba(items)
        classes = [str(label) for label in self.pipeline.classes_]
        transformer_scores = [
            scores for _label, _confidence, scores in self.transformer.predict(items)
        ]

        weight = float(self.transformer_weight)
        blended: list[dict[str, float]] = []
        for row, scores in zip(matrix, transformer_scores):
            merged = {
                label: (1.0 - weight) * float(value) + weight * float(scores.get(label, 0.0))
                for label, value in zip(classes, row)
            }
            for label in LABEL_ORDER:
                merged.setdefault(label, 0.0)
            blended.append(merged)
        return blended


def evaluate_hybrid(
    predictor: HybridIntentPredictor, examples: Sequence[Any]
) -> dict[str, Any]:
    """Per-class metrics of the blended predictions."""
    from app.ml.intent_model import evaluate_predictions

    if not examples:
        return {"sample_count": 0, "per_class": {}, "macro_avg": {}, "weighted_avg": {}}

    probabilities = predictor.predict_probabilities([example.text for example in examples])
    y_true = [example.label.value for example in examples]
    y_pred = [
        max(scores, key=lambda label: scores[label]) for scores in probabilities
    ]
    evaluation = evaluate_predictions(y_true, y_pred)
    evaluation["mean_confidence"] = round(
        sum(max(scores.values()) for scores in probabilities) / len(probabilities), 4
    )
    return evaluation


def save_hybrid_artifacts(
    *,
    pipeline: Any,
    transformer: Any,
    directory: Path | str,
    evaluation: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
    transformer_weight: float = DEFAULT_TRANSFORMER_WEIGHT,
) -> dict[str, Path]:
    """Write both models, the metadata and the evaluation report."""
    from app.ml.intent_transformer import TRANSFORMER_DIRNAME

    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    transformer_dir = target / TRANSFORMER_DIRNAME
    transformer_dir.mkdir(parents=True, exist_ok=True)

    model_path = target / MODEL_FILENAME
    partial = model_path.with_name(f"{MODEL_FILENAME}.part")
    joblib.dump(pipeline, partial)
    os.replace(partial, model_path)

    transformer.model.save_pretrained(transformer_dir)
    transformer.tokenizer.save_pretrained(transformer_dir)

    payload: dict[str, Any] = {
        "model_version": transformer.model_version,
        "backend": BACKEND_HYBRID,
        "labels": list(LABEL_ORDER),
        "class_definitions": dict(CLASS_DEFINITIONS),
        "transformer_directory": TRANSFORMER_DIRNAME,
        "blend": {"transformer_weight": float(transformer_weight)},
        "transformer_config": dict(transformer.metadata.get("config", {})),
    }
    if metadata:
        payload.update(metadata)
    payload["backend"] = BACKEND_HYBRID
    payload["blend"] = {"transformer_weight": float(transformer_weight)}

    metadata_path = target / METADATA_FILENAME
    metadata_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )

    evaluation_payload = evaluation or {}
    (target / EVALUATION_JSON_FILENAME).write_text(
        json.dumps(evaluation_payload, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )
    (target / EVALUATION_MD_FILENAME).write_text(
        render_evaluation_report(evaluation_payload, payload), encoding="utf-8"
    )

    return {
        "model": model_path,
        "transformer": transformer_dir,
        "metadata": metadata_path,
        "evaluation_json": target / EVALUATION_JSON_FILENAME,
        "evaluation_markdown": target / EVALUATION_MD_FILENAME,
    }


def load_hybrid_artifacts(directory: Path | str) -> HybridIntentPredictor:
    """Load a hybrid artifact from disk."""
    from app.ml.intent_transformer import load_transformer_artifacts

    source = Path(directory)
    metadata_path = source / METADATA_FILENAME
    if not metadata_path.is_file():
        raise IntentModelError(f"intent model metadata missing at {metadata_path}")

    model_path = source / MODEL_FILENAME
    if not model_path.is_file():
        raise IntentModelError(f"no intent model artifact at {model_path}")

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    pipeline = joblib.load(model_path)
    transformer = load_transformer_artifacts(source)
    weight = float(
        (metadata.get("blend") or {}).get("transformer_weight", DEFAULT_TRANSFORMER_WEIGHT)
    )

    return HybridIntentPredictor(
        pipeline=pipeline,
        transformer=transformer,
        transformer_weight=weight,
        model_version=str(metadata.get("model_version", transformer.model_version)),
        metadata=metadata,
    )


__all__ = [
    "BACKEND_HYBRID",
    "DEFAULT_TRANSFORMER_WEIGHT",
    "HybridIntentPredictor",
    "evaluate_hybrid",
    "load_hybrid_artifacts",
    "save_hybrid_artifacts",
]
