"""Train the sentence-level meeting intent classifier.

Usage (from ``backend/``)::

    ./.venv/Scripts/python.exe -m app.cli.train_intent \
        --dataset datasets/intent/ami_intent_dev.jsonl \
        --version v1.0.0 \
        --output-dir artifacts/intent

The command reads the labelled dataset, splits it by whole meetings (no
meeting can appear in two splits), trains the model on the train split,
evaluates it on the validation and the held-out test split and writes the
artifacts of the new model version::

    <output-dir>/<version>/model.joblib
    <output-dir>/<version>/metadata.json
    <output-dir>/<version>/evaluation_report.json
    <output-dir>/<version>/evaluation_report.md

The summary is printed to stdout as JSON; logs go to stderr.

Exit codes: 0 success, 1 training failed, 2 configuration/input problem.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.logging import configure_logging, stderr_stream
from app.domain.serialization import to_jsonable
from app.ml.intent_dataset import (
    DatasetError,
    class_distribution,
    load_intent_dataset,
    split_intent_dataset,
)
from app.ml.intent_model import (
    BACKEND_TFIDF_LOGREG,
    IntentModelConfig,
    IntentModelError,
    save_intent_artifacts,
    train_intent_model,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli.train_intent",
        description="Train and evaluate the meeting intent classifier.",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=None,
        help="Labelled dataset (JSONL/JSON). Defaults to SAMCI_INTENT_DATASET_PATH.",
    )
    parser.add_argument(
        "--version",
        default=None,
        help="Model version to write (default: SAMCI_INTENT_MODEL_VERSION).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Root for the model versions (default: SAMCI_INTENT_MODEL_ROOT).",
    )
    parser.add_argument("--seed", type=int, default=42, help="Split seed (default 42).")
    parser.add_argument(
        "--train-ratio", type=float, default=0.7, help="Train share (default 0.7)."
    )
    parser.add_argument(
        "--validation-ratio",
        type=float,
        default=0.15,
        help="Validation share (default 0.15).",
    )
    parser.add_argument(
        "--test-ratio", type=float, default=0.15, help="Test share (default 0.15)."
    )
    parser.add_argument(
        "--backend",
        choices=[BACKEND_TFIDF_LOGREG, "distilbert", "hybrid"],
        default=BACKEND_TFIDF_LOGREG,
        help="Model backend (default: tfidf_logreg).",
    )
    parser.add_argument(
        "--base-model",
        default="distilbert-base-uncased",
        help="Base checkpoint for the distilbert backend.",
    )
    parser.add_argument(
        "--epochs", type=int, default=3, help="Fine-tuning epochs (distilbert backend)."
    )
    parser.add_argument(
        "--batch-size", type=int, default=16, help="Batch size (distilbert backend)."
    )
    parser.add_argument(
        "--learning-rate",
        type=float,
        default=5e-5,
        help="Learning rate (distilbert backend).",
    )
    parser.add_argument(
        "--class-weight-power",
        type=float,
        default=1.0,
        help=(
            "Exponent on the inverse-frequency class weights: 0 = unweighted, "
            "1 = fully balanced, >1 boosts the rare classes further "
            "(distilbert backend)."
        ),
    )
    parser.add_argument(
        "--label-smoothing",
        type=float,
        default=0.0,
        help="Label smoothing of the weighted cross-entropy loss (distilbert backend).",
    )
    parser.add_argument(
        "--extra-class-weight",
        action="append",
        default=[],
        metavar="LABEL=FACTOR",
        help=(
            "Extra multiplier on the loss weight of one class, e.g. "
            "KEY_DECISION=2.0. Repeat the flag for several classes "
            "(distilbert/hybrid backends)."
        ),
    )
    parser.add_argument(
        "--train-split",
        choices=["train", "train+validation"],
        default="train",
        help=(
            "Split the model is fitted on. 'train+validation' refits on both "
            "before the held-out test split is scored (default: train)."
        ),
    )
    parser.add_argument(
        "--transformer-weight",
        type=float,
        default=0.5,
        help=(
            "Weight of the transformer in the blended probabilities of the "
            "hybrid backend (default: 0.5)."
        ),
    )
    parser.add_argument(
        "--tfidf-c",
        type=float,
        default=4.0,
        help="Inverse regularisation strength of the TF-IDF logistic regression.",
    )
    parser.add_argument(
        "--tfidf-ngram-max",
        type=int,
        default=2,
        help="Largest n-gram size of the TF-IDF vectoriser (default: 2).",
    )
    parser.add_argument(
        "--tfidf-sublinear-tf",
        choices=["true", "false"],
        default="true",
        help="Sublinear term frequency of the TF-IDF vectoriser (default: true).",
    )
    return parser


def _extra_class_weights(args: argparse.Namespace) -> dict[str, float]:
    """Parse the ``LABEL=FACTOR`` pairs of ``--extra-class-weight``."""
    weights: dict[str, float] = {}
    for item in args.extra_class_weight:
        label, separator, factor = item.partition("=")
        if not separator:
            raise ValueError(f"--extra-class-weight expects LABEL=FACTOR, got {item!r}")
        try:
            value = float(factor)
        except ValueError as exc:
            raise ValueError(
                f"--extra-class-weight expects a number for {label!r}, got {factor!r}"
            ) from exc
        if value <= 0:
            raise ValueError(f"--extra-class-weight for {label!r} must be positive")
        weights[label.strip()] = value
    return weights


def _tfidf_config(args: argparse.Namespace) -> IntentModelConfig:
    """TF-IDF hyper-parameters of the sparse half of the hybrid backend."""
    return IntentModelConfig(
        ngram_min=1,
        ngram_max=args.tfidf_ngram_max,
        c=args.tfidf_c,
        sublinear_tf=args.tfidf_sublinear_tf == "true",
        random_state=args.seed,
    )


def _dataset_metadata(dataset_path: Path, examples: tuple, splits: Any) -> dict[str, Any]:
    return {
        "path": str(dataset_path),
        "source": "AMI Meeting Corpus (edinburghcstr/ami, CC BY 4.0), "
        "hand-annotated for this project",
        "annotation": "manual, project-owned labels; no keyword auto-labelling",
        "sample_count": len(examples),
        "class_distribution": class_distribution(examples),
        "split_seed": splits.seed,
        "split_counts": {
            "train": len(splits.train),
            "validation": len(splits.validation),
            "test": len(splits.test),
        },
        "split_meeting_counts": {
            name: len(ids) for name, ids in splits.meeting_ids.items()
        },
        "split_strategy": "grouped by meeting_id (no meeting in two splits)",
    }


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    configure_logging(settings, stream=stderr_stream())

    dataset_path = args.dataset or settings.intent_dataset_path
    model_version = args.version or settings.intent_model_version
    output_root = args.output_dir or settings.intent_model_root

    try:
        examples = load_intent_dataset(dataset_path)
        splits = split_intent_dataset(
            examples,
            seed=args.seed,
            train_ratio=args.train_ratio,
            validation_ratio=args.validation_ratio,
            test_ratio=args.test_ratio,
        )
    except (DatasetError, OSError, ValueError) as exc:
        print(f"Dataset error: {exc}", file=sys.stderr)
        return 2

    dataset_metadata = _dataset_metadata(dataset_path, examples, splits)

    fit_examples = list(splits.train)
    if args.train_split == "train+validation":
        fit_examples.extend(splits.validation)
    dataset_metadata["fit_split"] = args.train_split
    dataset_metadata["fit_sample_count"] = len(fit_examples)
    if args.train_split == "train+validation":
        dataset_metadata["fit_note"] = (
            "the model was fitted on train+validation, so the validation metrics "
            "are in-sample; the test split is the only out-of-sample measurement"
        )

    try:
        if args.backend == "distilbert":
            return _train_distilbert(
                args,
                splits,
                fit_examples,
                dataset_metadata,
                output_root,
                model_version,
            )
        if args.backend == "hybrid":
            return _train_hybrid(
                args,
                splits,
                fit_examples,
                dataset_metadata,
                output_root,
                model_version,
            )

        trained = train_intent_model(
            fit_examples,
            splits.validation,
            model_version=model_version,
            config=IntentModelConfig(random_state=args.seed),
            dataset_metadata=dataset_metadata,
            test_examples=splits.test,
        )
        validation_metrics = trained.evaluation["validation"]
        test_metrics = trained.evaluation["test"]

        artifacts = save_intent_artifacts(trained, Path(output_root) / model_version)
    except IntentModelError as exc:
        print(f"Training failed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # pragma: no cover - unexpected failure
        print(f"Training failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    payload = {
        "status": "ok",
        "model_version": model_version,
        "backend": BACKEND_TFIDF_LOGREG,
        "dataset": dataset_metadata,
        "validation": validation_metrics,
        "test": test_metrics,
        "artifacts": {name: str(path) for name, path in artifacts.items()},
    }
    print(json.dumps(to_jsonable(payload), indent=2, ensure_ascii=False))
    return 0


def _train_distilbert(
    args: argparse.Namespace,
    splits: Any,
    fit_examples: list,
    dataset_metadata: dict[str, Any],
    output_root: Path,
    model_version: str,
) -> int:
    """Fine-tune the optional transformer backend."""
    from app.ml.intent_transformer import (
        IntentTransformerConfig,
        IntentTransformerTrainingError,
        IntentTransformerUnavailableError,
        evaluate_transformer,
        save_transformer_artifacts,
        train_distilbert_classifier,
    )

    config = IntentTransformerConfig(
        base_model=args.base_model,
        epochs=args.epochs,
        batch_size=args.batch_size,
        learning_rate=args.learning_rate,
        seed=args.seed,
        class_weight_power=args.class_weight_power,
        label_smoothing=args.label_smoothing,
        extra_class_weights=_extra_class_weights(args),
    )
    try:
        predictor, validation_metrics = train_distilbert_classifier(
            fit_examples,
            splits.validation,
            model_version=model_version,
            config=config,
        )
        test_metrics = evaluate_transformer(predictor, splits.test)
        metadata = dict(predictor.metadata)
        metadata["dataset"] = dataset_metadata
        predictor = type(predictor)(
            model=predictor.model,
            tokenizer=predictor.tokenizer,
            model_version=predictor.model_version,
            metadata=metadata,
        )
        artifacts = save_transformer_artifacts(
            predictor,
            Path(output_root) / model_version,
            evaluation={"validation": validation_metrics, "test": test_metrics},
        )
    except IntentTransformerUnavailableError as exc:
        print(f"Transformer backend unavailable: {exc}", file=sys.stderr)
        return 2
    except IntentTransformerTrainingError as exc:
        print(f"Transformer training failed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # pragma: no cover - unexpected failure
        print(f"Transformer training failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    payload = {
        "status": "ok",
        "model_version": model_version,
        "backend": "distilbert",
        "dataset": dataset_metadata,
        "validation": validation_metrics,
        "test": test_metrics,
        "artifacts": {name: str(path) for name, path in artifacts.items()},
    }
    print(json.dumps(to_jsonable(payload), indent=2, ensure_ascii=False))
    return 0


def _train_hybrid(
    args: argparse.Namespace,
    splits: Any,
    fit_examples: list,
    dataset_metadata: dict[str, Any],
    output_root: Path,
    model_version: str,
) -> int:
    """Train the hybrid backend (TF-IDF blended with the class-weighted transformer)."""
    from app.ml.intent_hybrid import (
        BACKEND_HYBRID,
        HybridIntentPredictor,
        evaluate_hybrid,
        save_hybrid_artifacts,
    )
    from app.ml.intent_transformer import (
        IntentTransformerConfig,
        IntentTransformerTrainingError,
        IntentTransformerUnavailableError,
        evaluate_transformer,
        train_distilbert_classifier,
    )

    config = IntentTransformerConfig(
        base_model=args.base_model,
        epochs=args.epochs,
        batch_size=args.batch_size,
        learning_rate=args.learning_rate,
        seed=args.seed,
        class_weight_power=args.class_weight_power,
        label_smoothing=args.label_smoothing,
        extra_class_weights=_extra_class_weights(args),
    )
    try:
        transformer_predictor, transformer_validation = train_distilbert_classifier(
            fit_examples,
            splits.validation,
            model_version=model_version,
            config=config,
        )
        transformer_test = evaluate_transformer(transformer_predictor, splits.test)

        trained = train_intent_model(
            fit_examples,
            splits.validation,
            model_version=model_version,
            config=_tfidf_config(args),
            dataset_metadata=dataset_metadata,
            test_examples=splits.test,
        )

        metadata = dict(transformer_predictor.metadata)
        metadata["dataset"] = dataset_metadata
        predictor = HybridIntentPredictor(
            pipeline=trained.pipeline,
            transformer=transformer_predictor,
            transformer_weight=args.transformer_weight,
            model_version=model_version,
            metadata=metadata,
        )

        validation_metrics = evaluate_hybrid(predictor, splits.validation)
        test_metrics = evaluate_hybrid(predictor, splits.test)

        artifacts = save_hybrid_artifacts(
            pipeline=trained.pipeline,
            transformer=transformer_predictor,
            directory=Path(output_root) / model_version,
            evaluation={
                "validation": validation_metrics,
                "test": test_metrics,
                "components": {
                    "tfidf_logreg": trained.evaluation,
                    "distilbert": {
                        "validation": transformer_validation,
                        "test": transformer_test,
                    },
                },
            },
            metadata={
                "created_at": metadata.get("created_at"),
                "training": metadata.get("training"),
                "dataset": dataset_metadata,
                "config": metadata.get("config"),
            },
            transformer_weight=args.transformer_weight,
        )
    except IntentTransformerUnavailableError as exc:
        print(f"Transformer backend unavailable: {exc}", file=sys.stderr)
        return 2
    except IntentTransformerTrainingError as exc:
        print(f"Transformer training failed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # pragma: no cover - unexpected failure
        print(f"Hybrid training failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    payload = {
        "status": "ok",
        "model_version": model_version,
        "backend": BACKEND_HYBRID,
        "dataset": dataset_metadata,
        "validation": validation_metrics,
        "test": test_metrics,
        "artifacts": {name: str(path) for name, path in artifacts.items()},
    }
    print(json.dumps(to_jsonable(payload), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
