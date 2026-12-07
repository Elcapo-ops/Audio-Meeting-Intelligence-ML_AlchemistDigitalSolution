"""Tests for the sentence-level meeting intent classification module."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.domain.intent import (
    IntentClassification,
    IntentLabel,
    IntentMetrics,
    CLASS_DEFINITIONS,
    LABEL_ORDER,
)
from app.ml.intent_dataset import (
    IntentExample,
    IntentSplits,
    DatasetError,
    DatasetLeakageError,
    class_distribution,
    load_intent_dataset,
    split_intent_dataset,
)
from app.ml.intent_model import (
    IntentModelConfig,
    build_pipeline,
    evaluate_predictions,
    evaluate_model,
    train_intent_model,
    save_intent_artifacts,
    load_intent_artifacts,
    render_evaluation_report,
)


# ---------------------------------------------------------------------------
# Dataset loading and validation tests
# ---------------------------------------------------------------------------


def test_load_intent_dataset_path_not_found() -> None:
    """Missing dataset file raises DatasetError."""
    with pytest.raises(DatasetError, match="dataset file not found"):
        load_intent_dataset(Path("/nonexistent/path.jsonl"))


def test_load_intent_dataset_empty_file(tmp_path: Path) -> None:
    """Empty dataset file raises DatasetError."""
    empty_file = tmp_path / "empty.jsonl"
    empty_file.write_text("")
    with pytest.raises(DatasetError, match="dataset file is empty"):
        load_intent_dataset(empty_file)


def test_load_intent_dataset_invalid_json(tmp_path: Path) -> None:
    """Malformed JSON raises DatasetError."""
    bad_file = tmp_path / "bad.jsonl"
    bad_file.write_text("not valid json\n")
    with pytest.raises(DatasetError, match="not valid JSON"):
        load_intent_dataset(bad_file)


def test_load_intent_dataset_missing_field(tmp_path: Path) -> None:
    """Row missing required field (text, label, meeting_id) raises DatasetError."""
    bad_file = tmp_path / "missing.jsonl"
    bad_file.write_text('{"text": "some text", "label": "ACTION_ITEM"}\n')
    with pytest.raises(DatasetError, match="has no meeting_id"):
        load_intent_dataset(bad_file)


def test_load_intent_dataset_invalid_label(tmp_path: Path) -> None:
    """Invalid label raises DatasetError."""
    bad_file = tmp_path / "invalid_label.jsonl"
    bad_file.write_text('{"text": "some text", "label": "NOT_A_LABEL", "meeting_id": "M1"}\n')
    with pytest.raises(DatasetError, match="Unknown intent label"):
        load_intent_dataset(bad_file)


def test_load_intent_dataset_label_conflict(tmp_path: Path) -> None:
    """Same text with different labels in same file raises DatasetLeakageError."""
    conflict_file = tmp_path / "conflict.jsonl"
    conflict_file.write_text(
        '{"text": "I will do this", "label": "ACTION_ITEM", "meeting_id": "M1"}\n'
        '{"text": "I will do this", "label": "QUESTION_BLOCKER", "meeting_id": "M2"}\n'
    )
    with pytest.raises(DatasetLeakageError, match="conflicting labels"):
        load_intent_dataset(conflict_file)


def test_class_distribution_counts_all_labels() -> None:
    """Distribution reports all four labels even when some have zero count."""
    examples = (
        IntentExample(text="item 1", label=IntentLabel.ACTION_ITEM, meeting_id="M1"),
        IntentExample(text="item 2", label=IntentLabel.ACTION_ITEM, meeting_id="M1"),
        IntentExample(text="item 3", label=IntentLabel.GENERAL_DISCUSSION, meeting_id="M2"),
    )
    dist = class_distribution(examples)
    assert dist["ACTION_ITEM"] == 2
    assert dist["KEY_DECISION"] == 0
    assert dist["QUESTION_BLOCKER"] == 0
    assert dist["GENERAL_DISCUSSION"] == 1


def test_split_intent_dataset_no_leakage(tmp_path: Path) -> None:
    """Split puts each meeting in only one partition."""
    dataset_file = tmp_path / "dataset.jsonl"
    dataset_file.write_text(
        '{"text": "first item", "label": "ACTION_ITEM", "meeting_id": "M1"}\n'
        '{"text": "second item", "label": "KEY_DECISION", "meeting_id": "M2"}\n'
        '{"text": "third item", "label": "QUESTION_BLOCKER", "meeting_id": "M3"}\n'
        '{"text": "fourth item", "label": "GENERAL_DISCUSSION", "meeting_id": "M4"}\n'
    )
    examples = load_intent_dataset(dataset_file)
    splits = split_intent_dataset(examples, seed=42, train_ratio=0.5, validation_ratio=0.25, test_ratio=0.25)
    
    # Check no meeting appears in multiple splits
    train_meetings = set(e.meeting_id for e in splits.train)
    val_meetings = set(e.meeting_id for e in splits.validation)
    test_meetings = set(e.meeting_id for e in splits.test)
    
    assert train_meetings & val_meetings == set()
    assert train_meetings & test_meetings == set()
    assert val_meetings & test_meetings == set()


# ---------------------------------------------------------------------------
# Model training and evaluation tests
# ---------------------------------------------------------------------------


def test_build_pipeline_returns_sklearn_pipeline() -> None:
    """Build pipeline creates valid scikit-learn pipeline."""
    pipeline = build_pipeline()
    assert hasattr(pipeline, "predict")
    assert hasattr(pipeline, "fit")
    assert hasattr(pipeline, "predict_proba")


def test_train_intent_model_requires_all_classes() -> None:
    """Training fails if class is missing from training set."""
    train_examples = (
        IntentExample(text="item 1", label=IntentLabel.ACTION_ITEM, meeting_id="M1"),
        IntentExample(text="item 2", label=IntentLabel.QUESTION_BLOCKER, meeting_id="M1"),
    )
    eval_examples = (
        IntentExample(text="item 3", label=IntentLabel.KEY_DECISION, meeting_id="M2"),
        IntentExample(text="item 4", label=IntentLabel.GENERAL_DISCUSSION, meeting_id="M2"),
    )
    with pytest.raises(Exception, match="does not contain every class"):
        train_intent_model(train_examples, eval_examples, model_version="v1.0.0")


def test_evaluate_predictions_returns_metrics() -> None:
    """Evaluation computes precision, recall, F1 for all labels."""
    y_true = ["ACTION_ITEM", "KEY_DECISION", "QUESTION_BLOCKER", "GENERAL_DISCUSSION"]
    y_pred = ["ACTION_ITEM", "KEY_DECISION", "QUESTION_BLOCKER", "ACTION_ITEM"]  # last is wrong
    
    metrics = evaluate_predictions(y_true, y_pred)
    
    assert "accuracy" in metrics
    assert "per_class" in metrics
    assert "confusion_matrix" in metrics
    assert "classification_report" in metrics
    
    # All labels should have per-class metrics
    for label in LABEL_ORDER:
        assert label in metrics["per_class"]
        assert "precision" in metrics["per_class"][label]
        assert "recall" in metrics["per_class"][label]
        assert "f1" in metrics["per_class"][label]


def test_evaluate_model_with_empty_set() -> None:
    """Evaluating empty set returns valid but empty metrics."""
    pipeline = build_pipeline()
    # Need to fit on something first (LogisticRegression needs at least two classes)
    pipeline.fit(
        ["test action item", "test general discussion"],
        ["ACTION_ITEM", "GENERAL_DISCUSSION"],
    )
    
    metrics = evaluate_model(pipeline, ())
    
    assert metrics["sample_count"] == 0
    assert metrics["accuracy"] == 0.0


def test_save_and_load_artifacts_roundtrip(tmp_path: Path) -> None:
    """Model saved to disk can be loaded back."""
    # Create training data with all classes
    train_examples = tuple(
        IntentExample(
            text=f"action item {i}" if i % 4 == 0
            else f"key decision {i}" if i % 4 == 1
            else f"question {i}" if i % 4 == 2
            else f"general discussion {i}",
            label=list(IntentLabel)[i % 4],
            meeting_id=f"M{i // 4}",
        )
        for i in range(8)
    )
    eval_examples = train_examples[:2] + train_examples[2:4]
    
    config = IntentModelConfig()
    trained = train_intent_model(
        train_examples,
        eval_examples,
        model_version="v1.0.0",
        config=config,
    )
    
    # Save artifacts
    artifact_dir = tmp_path / "v1.0.0"
    artifacts = save_intent_artifacts(trained, artifact_dir)
    
    # Check all expected files exist
    assert artifacts["model"].exists()
    assert artifacts["metadata"].exists()
    assert artifacts["evaluation_json"].exists()
    assert artifacts["evaluation_markdown"].exists()
    
    # Load back and verify
    loaded = load_intent_artifacts(artifact_dir)
    assert loaded.model_version == "v1.0.0"
    
    # Can make predictions
    predictions = loaded.pipeline.predict(["some test text"])
    assert len(predictions) == 1


def test_render_evaluation_report_with_validation_and_test() -> None:
    """Evaluation report includes both validation and test sections."""
    evaluation = {
        "validation": {"sample_count": 10, "accuracy": 0.85},
        "test": {"sample_count": 20, "accuracy": 0.80},
        "labels": LABEL_ORDER,
    }
    metadata = {"model_version": "v1.0.0", "backend": "tfidf_logreg"}
    
    report = render_evaluation_report(evaluation, metadata)
    
    assert "# Intent classification - evaluation report" in report
    assert "## Validation set" in report
    assert "## Test set" in report
    assert "Test accuracy:" in report


# ---------------------------------------------------------------------------
# Model artifacts and metrics tests
# ---------------------------------------------------------------------------


def test_model_artifacts_have_required_fields(tmp_path: Path) -> None:
    """Saved model artifacts contain all required fields."""
    train_examples = tuple(
        IntentExample(
            text=f"sample text {i}",
            label=list(IntentLabel)[i % 4],
            meeting_id=f"M{i}",
        )
        for i in range(8)
    )
    eval_examples = train_examples[:4]
    
    trained = train_intent_model(
        train_examples,
        eval_examples,
        model_version="v1.0.0",
    )
    
    artifact_dir = tmp_path / "v1.0.0"
    artifacts = save_intent_artifacts(trained, artifact_dir)
    
    # Check metadata.json fields
    metadata_text = artifacts["metadata"].read_text()
    metadata = json.loads(metadata_text)
    
    assert metadata["model_version"] == "v1.0.0"
    assert metadata["backend"] == "tfidf_logreg"
    assert "created_at" in metadata
    assert metadata["labels"] == list(LABEL_ORDER)
    assert "class_definitions" in metadata
    assert "config" in metadata
    
    # Check evaluation_report.json has validation and test
    eval_text = artifacts["evaluation_json"].read_text()
    eval_data = json.loads(eval_text)
    assert "validation" in eval_data
    assert "test" in eval_data


# ---------------------------------------------------------------------------
# Integration tests with the hand-labelled dataset
# ---------------------------------------------------------------------------

DATASET_PATH = Path(__file__).resolve().parents[1] / "datasets" / "intent" / "ami_intent_dev.jsonl"


def test_hand_labelled_dataset_loads() -> None:
    """The AMI development dataset loads successfully."""
    dataset_path = DATASET_PATH
    examples = load_intent_dataset(dataset_path)
    
    assert len(examples) >= 50, "Dataset should have at least 50 labelled examples"
    
    # Check all labels are represented
    labels = {ex.label for ex in examples}
    assert IntentLabel.ACTION_ITEM in labels
    assert IntentLabel.KEY_DECISION in labels
    assert IntentLabel.QUESTION_BLOCKER in labels
    assert IntentLabel.GENERAL_DISCUSSION in labels


def test_hand_labelled_dataset_split_is_leakage_free() -> None:
    """Splitting the labelled dataset produces leakage-free partitions."""
    dataset_path = DATASET_PATH
    examples = load_intent_dataset(dataset_path)
    
    splits = split_intent_dataset(examples, seed=42)
    
    # Verify no meeting in multiple splits
    train_ids = {ex.meeting_id for ex in splits.train}
    val_ids = {ex.meeting_id for ex in splits.validation}
    test_ids = {ex.meeting_id for ex in splits.test}
    
    assert train_ids & val_ids == set(), "Meeting leaked between train and validation"
    assert train_ids & test_ids == set(), "Meeting leaked between train and test"
    assert val_ids & test_ids == set(), "Meeting leaked between validation and test"
    
    # Verify all examples are accounted for
    total = len(splits.train) + len(splits.validation) + len(splits.test)
    assert total == len(examples), "Not all examples accounted for in splits"


def test_hand_labelled_dataset_train_requires_all_classes() -> None:
    """Training on the labelled dataset succeeds with all classes present."""
    dataset_path = DATASET_PATH
    examples = load_intent_dataset(dataset_path)
    
    splits = split_intent_dataset(examples, seed=42)
    
    # Verify train split has all classes
    train_labels = {ex.label for ex in splits.train}
    assert all(label in train_labels for label in IntentLabel), \
        f"Missing labels in train: {set(IntentLabel) - train_labels}"


# ---------------------------------------------------------------------------
# IntentClassification dataclass tests
# ---------------------------------------------------------------------------


def test_intent_classification_to_dict() -> None:
    """Classification serializes correctly."""
    classification = IntentClassification(
        label=IntentLabel.ACTION_ITEM,
        confidence=0.95,
        model_version="v1.0.0",
        probabilities={"ACTION_ITEM": 0.95, "KEY_DECISION": 0.03, "QUESTION_BLOCKER": 0.01, "GENERAL_DISCUSSION": 0.01},
    )
    
    result = classification.to_dict()
    
    assert result["intent_label"] == "ACTION_ITEM"
    assert result["intent_confidence"] == 0.95
    assert result["model_version"] == "v1.0.0"
    assert "probabilities" in result


# ---------------------------------------------------------------------------
# Minority-class handling of the transformer backend
# ---------------------------------------------------------------------------


def test_transformer_config_exposes_minority_handling_options() -> None:
    """The transformer config carries the class-weight and smoothing knobs."""
    from app.ml.intent_transformer import IntentTransformerConfig

    config = IntentTransformerConfig(class_weight_power=1.25, label_smoothing=0.05)
    payload = config.to_dict()

    assert payload["class_weight_power"] == 1.25
    assert payload["label_smoothing"] == 0.05


def test_class_weights_boost_the_rare_classes() -> None:
    """Inverse-frequency weights rank the rare classes above the majority."""
    pytest.importorskip("torch")
    from app.ml.intent_transformer import class_weights

    labels = (
        ["GENERAL_DISCUSSION"] * 8
        + ["QUESTION_BLOCKER"] * 4
        + ["ACTION_ITEM"] * 2
        + ["KEY_DECISION"]
    )
    balanced = {
        label: float(weight)
        for label, weight in zip(LABEL_ORDER, class_weights(labels, power=1.0))
    }

    assert (
        balanced["KEY_DECISION"]
        > balanced["ACTION_ITEM"]
        > balanced["QUESTION_BLOCKER"]
        > balanced["GENERAL_DISCUSSION"]
    )

    # Power 0 is plain (unweighted) cross-entropy.
    unweighted = class_weights(labels, power=0.0)
    assert all(float(weight) == pytest.approx(1.0) for weight in unweighted)

    # A larger power amplifies the gap between the rare and the common class.
    boosted = {
        label: float(weight)
        for label, weight in zip(LABEL_ORDER, class_weights(labels, power=1.25))
    }
    assert (
        boosted["KEY_DECISION"] / boosted["GENERAL_DISCUSSION"]
        > balanced["KEY_DECISION"] / balanced["GENERAL_DISCUSSION"]
    )


def test_class_weights_apply_extra_class_multipliers() -> None:
    """An extra multiplier only touches the class it names."""
    pytest.importorskip("torch")
    from app.ml.intent_transformer import class_weights

    labels = (
        ["GENERAL_DISCUSSION"] * 8
        + ["QUESTION_BLOCKER"] * 4
        + ["ACTION_ITEM"] * 2
        + ["KEY_DECISION"]
    )
    balanced = class_weights(labels, power=1.0)
    boosted = class_weights(labels, power=1.0, extra_weights={"KEY_DECISION": 2.0})

    assert float(boosted[LABEL_ORDER.index("KEY_DECISION")]) == pytest.approx(
        2.0 * float(balanced[LABEL_ORDER.index("KEY_DECISION")])
    )
    for label in ("GENERAL_DISCUSSION", "QUESTION_BLOCKER", "ACTION_ITEM"):
        assert float(boosted[LABEL_ORDER.index(label)]) == pytest.approx(
            float(balanced[LABEL_ORDER.index(label)])
        )

    with pytest.raises(ValueError, match="unknown intent label"):
        class_weights(labels, power=1.0, extra_weights={"NOT_A_LABEL": 2.0})


# ---------------------------------------------------------------------------
# Class definitions tests
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Hybrid backend tests
# ---------------------------------------------------------------------------


class _FakePipeline:
    """Minimal stand-in for the TF-IDF pipeline used by the hybrid backend."""

    classes_ = ["ACTION_ITEM", "GENERAL_DISCUSSION"]

    def predict_proba(self, texts):
        return [[0.4, 0.6] for _ in texts]


class _FakeTransformer:
    """Minimal stand-in for the fine-tuned transformer."""

    def predict(self, texts):
        return [
            (
                "ACTION_ITEM",
                0.8,
                {"ACTION_ITEM": 0.8, "GENERAL_DISCUSSION": 0.2},
            )
            for _ in texts
        ]


def test_hybrid_predictor_blends_both_models() -> None:
    """The hybrid backend averages the probabilities of both models."""
    from app.ml.intent_hybrid import HybridIntentPredictor

    predictor = HybridIntentPredictor(
        pipeline=_FakePipeline(),
        transformer=_FakeTransformer(),
        transformer_weight=0.5,
    )

    scores = predictor.predict_probabilities(["some sentence"])[0]

    assert scores["ACTION_ITEM"] == pytest.approx(0.6)
    assert scores["GENERAL_DISCUSSION"] == pytest.approx(0.4)
    assert set(LABEL_ORDER).issubset(scores)


def test_hybrid_predictor_weight_selects_a_single_model() -> None:
    """Weight 0 keeps the TF-IDF model, weight 1 keeps the transformer."""
    from app.ml.intent_hybrid import HybridIntentPredictor

    sklearn_only = HybridIntentPredictor(
        pipeline=_FakePipeline(),
        transformer=_FakeTransformer(),
        transformer_weight=0.0,
    ).predict_probabilities(["some sentence"])[0]
    transformer_only = HybridIntentPredictor(
        pipeline=_FakePipeline(),
        transformer=_FakeTransformer(),
        transformer_weight=1.0,
    ).predict_probabilities(["some sentence"])[0]

    assert sklearn_only["ACTION_ITEM"] == pytest.approx(0.4)
    assert transformer_only["ACTION_ITEM"] == pytest.approx(0.8)


def test_hybrid_predictor_handles_empty_input() -> None:
    """An empty text list produces no predictions."""
    from app.ml.intent_hybrid import HybridIntentPredictor

    predictor = HybridIntentPredictor(
        pipeline=_FakePipeline(),
        transformer=_FakeTransformer(),
    )

    assert predictor.predict_probabilities([]) == []


# ---------------------------------------------------------------------------
# Decision-cue promotion
# ---------------------------------------------------------------------------


def test_decision_cue_promotes_explicit_decisions() -> None:
    """An explicit decision verb outranks a slightly better general score."""
    from app.services.intent import _classification_from_scores

    scores = {
        "ACTION_ITEM": 0.34,
        "KEY_DECISION": 0.20,
        "QUESTION_BLOCKER": 0.17,
        "GENERAL_DISCUSSION": 0.29,
    }
    result = _classification_from_scores(
        "We decided to move the mobile release to March.", scores, "v-test"
    )

    assert result.label is IntentLabel.KEY_DECISION
    # Confidence stays the model's own KEY_DECISION probability.
    assert result.confidence == pytest.approx(0.20)


def test_decision_cue_respects_the_probability_floor() -> None:
    """No promotion when the model gives KEY_DECISION almost no mass."""
    from app.services.intent import _classification_from_scores

    scores = {"ACTION_ITEM": 0.5, "KEY_DECISION": 0.05, "GENERAL_DISCUSSION": 0.45}
    result = _classification_from_scores(
        "We decided to move the release.", scores, "v-test"
    )

    assert result.label is IntentLabel.ACTION_ITEM


def test_decision_cue_ignores_negations_and_plain_sentences() -> None:
    """A negated cue is an open question; a cue-free sentence is untouched."""
    from app.services.intent import _classification_from_scores

    negated = {"GENERAL_DISCUSSION": 0.5, "KEY_DECISION": 0.3}
    assert (
        _classification_from_scores("We haven't decided yet.", negated, "v-test").label
        is IntentLabel.GENERAL_DISCUSSION
    )

    plain = {"ACTION_ITEM": 0.6, "KEY_DECISION": 0.2}
    assert (
        _classification_from_scores(
            "Sarah will prepare the budget summary.", plain, "v-test"
        ).label
        is IntentLabel.ACTION_ITEM
    )


def test_decision_cue_can_be_disabled() -> None:
    """The promotion is configurable off."""
    from app.services.intent import _classification_from_scores

    scores = {"GENERAL_DISCUSSION": 0.5, "KEY_DECISION": 0.2}
    result = _classification_from_scores(
        "We decided to move the release.", scores, "v-test", promote_decision_cue=False
    )

    assert result.label is IntentLabel.GENERAL_DISCUSSION


def test_class_definitions_have_all_labels() -> None:
    """Class definitions cover all intent labels."""
    for label in IntentLabel:
        assert label.value in CLASS_DEFINITIONS, f"Missing definition for {label.value}"
        assert len(CLASS_DEFINITIONS[label.value]) > 0
