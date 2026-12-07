"""TF-IDF + Logistic Regression intent classifier (the default backend).

The classifier is a real scikit-learn pipeline: a TF-IDF vectoriser followed
by a multinomial logistic regression trained with ``class_weight="balanced"``
so that the rare classes (KEY_DECISION, ACTION_ITEM) are not drowned out by
the dominant GENERAL_DISCUSSION class.

Nothing in this module looks at keywords to decide a label: the label comes
from ``predict_proba`` on the trained pipeline. Keyword-ish phrases only enter
the model as n-gram features, exactly like any other word.

Artifacts written per model version::

    <model_root>/<version>/model.joblib
    <model_root>/<version>/metadata.json
    <model_root>/<version>/evaluation_report.json
    <model_root>/<version>/evaluation_report.md
"""

from __future__ import annotations

import json
import os
import platform
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import joblib
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    classification_report,
    confusion_matrix,
    precision_recall_fscore_support,
)
from sklearn.pipeline import Pipeline

from app.domain.intent import CLASS_DEFINITIONS, LABEL_ORDER, IntentLabel
from app.ml.intent_dataset import IntentExample, class_distribution

#: Backend identifier stored in the metadata of every artifact.
BACKEND_TFIDF_LOGREG = "tfidf_logreg"

MODEL_FILENAME = "model.joblib"
METADATA_FILENAME = "metadata.json"
EVALUATION_JSON_FILENAME = "evaluation_report.json"
EVALUATION_MD_FILENAME = "evaluation_report.md"


class IntentModelError(Exception):
    """Training or loading the intent model failed."""


@dataclass(frozen=True, slots=True)
class IntentModelConfig:
    """Hyper-parameters of the TF-IDF + logistic regression pipeline."""

    ngram_min: int = 1
    ngram_max: int = 2
    min_df: int = 1
    sublinear_tf: bool = True
    strip_accents: str = "unicode"
    lowercase: bool = True
    c: float = 4.0
    max_iter: int = 2000
    solver: str = "lbfgs"
    class_weight: str = "balanced"
    random_state: int = 42

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class TrainedIntentModel:
    """A fitted pipeline plus everything needed to reproduce and report it."""

    pipeline: Pipeline
    config: IntentModelConfig
    model_version: str
    metadata: dict[str, Any] = field(default_factory=dict)
    evaluation: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LoadedIntentModel:
    """An artifact loaded from disk."""

    pipeline: Pipeline
    metadata: dict[str, Any]
    directory: Path

    @property
    def model_version(self) -> str:
        return str(self.metadata.get("model_version", "unknown"))

    @property
    def backend(self) -> str:
        return str(self.metadata.get("backend", BACKEND_TFIDF_LOGREG))


def build_pipeline(config: IntentModelConfig | None = None) -> Pipeline:
    """Create the (unfitted) TF-IDF + logistic regression pipeline."""
    config = config or IntentModelConfig()
    vectorizer = TfidfVectorizer(
        ngram_range=(config.ngram_min, config.ngram_max),
        min_df=config.min_df,
        sublinear_tf=config.sublinear_tf,
        strip_accents=config.strip_accents,
        lowercase=config.lowercase,
    )
    classifier = LogisticRegression(
        C=config.c,
        class_weight=config.class_weight,
        max_iter=config.max_iter,
        solver=config.solver,
        random_state=config.random_state,
    )
    return Pipeline([("tfidf", vectorizer), ("classifier", classifier)])


def evaluate_predictions(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    *,
    labels: Sequence[str] = LABEL_ORDER,
) -> dict[str, Any]:
    """Precision / recall / F1 per class plus the confusion matrix.

    ``labels`` fixes the order of the confusion matrix rows (actual) and
    columns (predicted), so two reports can be compared directly.
    """
    label_list = list(labels)
    precision, recall, f1, support = precision_recall_fscore_support(
        y_true,
        y_pred,
        labels=label_list,
        zero_division=0,
    )
    per_class: dict[str, dict[str, Any]] = {}
    for index, label in enumerate(label_list):
        per_class[label] = {
            "precision": round(float(precision[index]), 4),
            "recall": round(float(recall[index]), 4),
            "f1": round(float(f1[index]), 4),
            "support": int(support[index]),
        }

    matrix = confusion_matrix(y_true, y_pred, labels=label_list)
    total = int(matrix.sum())
    accuracy = float((matrix.trace() / total)) if total else 0.0

    report = classification_report(
        y_true,
        y_pred,
        labels=label_list,
        target_names=label_list,
        zero_division=0,
        output_dict=True,
    )

    return {
        "sample_count": total,
        "labels": label_list,
        "accuracy": round(accuracy, 4),
        "per_class": per_class,
        "macro_avg": {
            "precision": round(float(report["macro avg"]["precision"]), 4),
            "recall": round(float(report["macro avg"]["recall"]), 4),
            "f1": round(float(report["macro avg"]["f1-score"]), 4),
            "support": int(report["macro avg"]["support"]),
        },
        "weighted_avg": {
            "precision": round(float(report["weighted avg"]["precision"]), 4),
            "recall": round(float(report["weighted avg"]["recall"]), 4),
            "f1": round(float(report["weighted avg"]["f1-score"]), 4),
            "support": int(report["weighted avg"]["support"]),
        },
        "confusion_matrix": {
            "labels": label_list,
            "rows": "actual",
            "columns": "predicted",
            "matrix": [[int(value) for value in row] for row in matrix],
        },
        "classification_report": {
            key: value for key, value in report.items() if isinstance(value, dict)
        },
    }


def evaluate_model(
    pipeline: Pipeline, examples: Sequence[IntentExample]
) -> dict[str, Any]:
    """Evaluate an already-fitted pipeline on a set of examples."""
    if not examples:
        return {
            "sample_count": 0,
            "labels": list(LABEL_ORDER),
            "accuracy": 0.0,
            "per_class": {},
            "macro_avg": {},
            "weighted_avg": {},
            "confusion_matrix": {"labels": list(LABEL_ORDER), "matrix": []},
            "classification_report": {},
        }
    predictions = pipeline.predict([example.text for example in examples])
    return evaluate_predictions(
        [example.label.value for example in examples],
        [str(prediction) for prediction in predictions],
    )


def train_intent_model(
    train_examples: Sequence[IntentExample],
    evaluation_examples: Sequence[IntentExample],
    *,
    model_version: str,
    config: IntentModelConfig | None = None,
    dataset_metadata: dict[str, Any] | None = None,
    test_examples: Sequence[IntentExample] | None = None,
) -> TrainedIntentModel:
    """Fit the pipeline on ``train_examples`` and evaluate it.

    ``evaluation_examples`` is the validation split during training and the
    held-out test split when the caller re-evaluates a trained model.
    ``test_examples`` is an optional held-out test split; when it is not given
    the validation split is reported for the test section as well.

    The returned evaluation always carries a ``validation`` and a ``test``
    section, so the artifacts have the same shape however the model was trained.
    """
    config = config or IntentModelConfig()
    if not train_examples:
        raise IntentModelError("training set is empty")
    if not evaluation_examples:
        raise IntentModelError("evaluation set is empty")

    train_labels = {example.label.value for example in train_examples}
    if train_labels != set(LABEL_ORDER):
        missing = sorted(set(LABEL_ORDER) - train_labels)
        raise IntentModelError(
            "training set does not contain every class; missing: " + ", ".join(missing)
        )

    pipeline = build_pipeline(config)
    texts = [example.text for example in train_examples]
    targets = [example.label.value for example in train_examples]
    pipeline.fit(texts, targets)

    evaluation = evaluate_predictions(
        [example.label.value for example in evaluation_examples],
        list(pipeline.predict([example.text for example in evaluation_examples])),
    )
    validation_metrics = evaluation

    held_out_test = list(test_examples) if test_examples else list(evaluation_examples)
    test_metrics = evaluate_predictions(
        [example.label.value for example in held_out_test],
        list(pipeline.predict([example.text for example in held_out_test])),
    )
    evaluation = {**test_metrics, "validation": validation_metrics, "test": test_metrics}

    metadata: dict[str, Any] = {
        "model_version": model_version,
        "backend": BACKEND_TFIDF_LOGREG,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "labels": list(LABEL_ORDER),
        "class_definitions": dict(CLASS_DEFINITIONS),
        "config": config.to_dict(),
        "training": {
            "sample_count": len(train_examples),
            "class_distribution": class_distribution(train_examples),
            "meeting_count": len({example.meeting_id for example in train_examples}),
        },
        "evaluation": {
            "sample_count": len(held_out_test),
            "class_distribution": class_distribution(held_out_test),
            "validation": validation_metrics,
            "test": test_metrics,
        },
        "library_versions": {
            "scikit-learn": sklearn.__version__,
            "joblib": joblib.__version__,
            "python": platform.python_version(),
        },
    }
    if dataset_metadata:
        metadata["dataset"] = dataset_metadata

    return TrainedIntentModel(
        pipeline=pipeline,
        config=config,
        model_version=model_version,
        metadata=metadata,
        evaluation=evaluation,
    )


def save_intent_artifacts(
    trained: TrainedIntentModel,
    directory: Path | str,
    *,
    metadata_extra: dict[str, Any] | None = None,
) -> dict[str, Path]:
    """Write the model, its metadata and the evaluation report to ``directory``."""
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)

    metadata = dict(trained.metadata)
    if metadata_extra:
        metadata.update(metadata_extra)

    model_path = target / MODEL_FILENAME
    metadata_path = target / METADATA_FILENAME
    evaluation_json_path = target / EVALUATION_JSON_FILENAME
    evaluation_md_path = target / EVALUATION_MD_FILENAME

    partial = model_path.with_name(f"{MODEL_FILENAME}.part")
    joblib.dump(trained.pipeline, partial)
    os.replace(partial, model_path)

    _write_json(metadata_path, metadata)
    _write_json(evaluation_json_path, trained.evaluation)
    evaluation_md_path.write_text(
        render_evaluation_report(trained.evaluation, metadata), encoding="utf-8"
    )

    return {
        "model": model_path,
        "metadata": metadata_path,
        "evaluation_json": evaluation_json_path,
        "evaluation_markdown": evaluation_md_path,
    }


def load_intent_artifacts(directory: Path | str) -> LoadedIntentModel:
    """Load a saved model version from disk."""
    source = Path(directory)
    model_path = source / MODEL_FILENAME
    metadata_path = source / METADATA_FILENAME
    if not model_path.is_file():
        raise IntentModelError(
            f"no intent model artifact at {model_path}; train one with "
            "python -m app.cli.train_intent"
        )
    if not metadata_path.is_file():
        raise IntentModelError(f"intent model metadata missing at {metadata_path}")

    pipeline = joblib.load(model_path)
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    return LoadedIntentModel(pipeline=pipeline, metadata=metadata, directory=source)


def render_evaluation_report(
    evaluation: dict[str, Any], metadata: dict[str, Any]
) -> str:
    """Human-readable evaluation report (Markdown).

    Accepts either a single evaluation payload or a payload with
    ``validation``/``test`` sub-reports (as written by the training CLI).
    """
    splits: dict[str, dict[str, Any]] = {}
    if "validation" in evaluation and "test" in evaluation:
        splits = {
            "Validation set": evaluation["validation"],
            "Test set": evaluation["test"],
        }
    else:
        splits = {"Evaluation set": evaluation}

    headline = splits.get("Test set", next(iter(splits.values())))
    lines: list[str] = [
        "# Intent classification - evaluation report",
        "",
        f"- Model version: `{metadata.get('model_version', 'unknown')}`",
        f"- Backend: `{metadata.get('backend', BACKEND_TFIDF_LOGREG)}`",
        f"- Created: {metadata.get('created_at', 'unknown')}",
        f"- Test accuracy: {headline.get('accuracy', 0.0)}",
        f"- Test macro F1: {headline.get('macro_avg', {}).get('f1', 0.0)}",
    ]

    for name, payload in splits.items():
        labels: list[str] = list(payload.get("labels", LABEL_ORDER))
        per_class: dict[str, dict[str, Any]] = payload.get("per_class", {})
        macro: dict[str, Any] = payload.get("macro_avg", {})
        weighted: dict[str, Any] = payload.get("weighted_avg", {})
        matrix: dict[str, Any] = payload.get("confusion_matrix", {})

        lines += [
            "",
            f"## {name}",
            "",
            f"Samples: {payload.get('sample_count', 0)} | "
            f"accuracy: {payload.get('accuracy', 0.0)}",
            "",
            "### Per-class metrics",
            "",
            "| Class | Precision | Recall | F1 | Support |",
            "|---|---|---|---|---|",
        ]
        for label in labels:
            scores = per_class.get(label, {})
            lines.append(
                f"| {label} | {scores.get('precision', 0.0)} | {scores.get('recall', 0.0)} "
                f"| {scores.get('f1', 0.0)} | {scores.get('support', 0)} |"
            )
        lines += [
            "",
            "### Aggregates",
            "",
            "| Average | Precision | Recall | F1 | Support |",
            "|---|---|---|---|---|",
            f"| macro | {macro.get('precision', 0.0)} | {macro.get('recall', 0.0)} "
            f"| {macro.get('f1', 0.0)} | {macro.get('support', 0)} |",
            f"| weighted | {weighted.get('precision', 0.0)} | {weighted.get('recall', 0.0)} "
            f"| {weighted.get('f1', 0.0)} | {weighted.get('support', 0)} |",
            "",
            "### Confusion matrix",
            "",
            "Rows are the true label, columns the predicted label.",
            "",
            "| actual \\ predicted | " + " | ".join(labels) + " |",
            "|---|" + "---|" * len(labels),
        ]
        for label, row in zip(labels, matrix.get("matrix", [])):
            lines.append(f"| {label} | " + " | ".join(str(value) for value in row) + " |")

    lines += ["", "## Class definitions", ""]
    for label, definition in (metadata.get("class_definitions") or CLASS_DEFINITIONS).items():
        lines.append(f"- **{label}**: {definition}")

    dataset = metadata.get("dataset")
    if dataset:
        lines += ["", "## Dataset", ""]
        for key, value in dataset.items():
            lines.append(f"- {key}: {value}")

    lines.append("")
    return "\n".join(lines)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    partial = path.with_name(f"{path.name}.part")
    partial.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )
    os.replace(partial, path)


__all__ = [
    "BACKEND_TFIDF_LOGREG",
    "IntentModelConfig",
    "IntentModelError",
    "LoadedIntentModel",
    "TrainedIntentModel",
    "build_pipeline",
    "evaluate_model",
    "evaluate_predictions",
    "load_intent_artifacts",
    "render_evaluation_report",
    "save_intent_artifacts",
    "train_intent_model",
]
