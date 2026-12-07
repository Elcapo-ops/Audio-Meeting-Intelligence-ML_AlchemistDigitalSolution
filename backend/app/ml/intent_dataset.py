"""Loading, validating and splitting the labelled intent dataset.

The dataset is a JSON Lines file (or a JSON array) where every row is one
annotated utterance::

    {"text": "I will send the report tomorrow.", "label": "ACTION_ITEM",
     "meeting_id": "EN2001a", "source": "ami"}

Rules enforced here:

* the label must be one of the four supported classes;
* every row needs a ``meeting_id``, because splits are made on whole meetings
  so that no meeting can appear in two splits (the usual leakage route);
* the same utterance must not carry two different labels;
* a long repeated utterance across two splits is rejected, because that would
  leak the test set into training.

Splits are reproducible: the same seed and the same input always produce the
same train/validation/test partition.
"""

from __future__ import annotations

import json
import random
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from app.domain.intent import IntentLabel

#: Repeated utterances shorter than this are common meeting back-channel
#: ("yeah", "okay") and are not treated as leakage, only reported.
LEAKAGE_MIN_TOKENS = 8

_WHITESPACE = re.compile(r"\s+")


class DatasetError(Exception):
    """The labelled dataset is malformed."""


class DatasetLeakageError(DatasetError):
    """The split would leak data between train, validation and test."""


@dataclass(frozen=True, slots=True)
class IntentExample:
    """One labelled utterance."""

    text: str
    label: IntentLabel
    meeting_id: str
    source: str = "manual"
    example_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "text": self.text,
            "label": self.label.value,
            "meeting_id": self.meeting_id,
            "source": self.source,
        }
        if self.example_id:
            payload["example_id"] = self.example_id
        return payload

    @classmethod
    def from_dict(cls, payload: dict[str, Any], *, index: int | None = None) -> IntentExample:
        if not isinstance(payload, dict):
            raise DatasetError(f"dataset row {index} is not a JSON object")

        text = str(payload.get("text", "")).strip()
        if not text:
            raise DatasetError(f"dataset row {index} has no text")

        raw_label = payload.get("label", payload.get("intent_label"))
        if raw_label is None:
            raise DatasetError(f"dataset row {index} has no label")
        try:
            label = IntentLabel.parse(raw_label)
        except ValueError as exc:
            raise DatasetError(f"dataset row {index}: {exc}") from exc

        meeting_id = str(payload.get("meeting_id", payload.get("group", ""))).strip()
        if not meeting_id:
            raise DatasetError(
                f"dataset row {index} has no meeting_id; group-level splits need one"
            )

        return cls(
            text=text,
            label=label,
            meeting_id=meeting_id,
            source=str(payload.get("source", "manual")),
            example_id=(
                str(payload["example_id"]) if payload.get("example_id") is not None else None
            ),
        )


@dataclass(frozen=True, slots=True)
class IntentSplits:
    """A reproducible, leakage-free partition of the dataset."""

    train: tuple[IntentExample, ...]
    validation: tuple[IntentExample, ...]
    test: tuple[IntentExample, ...]
    seed: int

    @property
    def meeting_ids(self) -> dict[str, tuple[str, ...]]:
        return {
            "train": tuple(sorted({item.meeting_id for item in self.train})),
            "validation": tuple(sorted({item.meeting_id for item in self.validation})),
            "test": tuple(sorted({item.meeting_id for item in self.test})),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "counts": {
                "train": len(self.train),
                "validation": len(self.validation),
                "test": len(self.test),
            },
            "meeting_ids": {
                name: list(ids) for name, ids in self.meeting_ids.items()
            },
            "class_distribution": {
                "train": class_distribution(self.train),
                "validation": class_distribution(self.validation),
                "test": class_distribution(self.test),
            },
        }


def normalize_text(text: str) -> str:
    """Case- and whitespace-insensitive key used for duplicate detection."""
    return _WHITESPACE.sub(" ", str(text).strip().lower())


def class_distribution(examples: Iterable[IntentExample]) -> dict[str, int]:
    """Number of examples per label, always listing all four labels."""
    counts = {label.value: 0 for label in IntentLabel}
    for example in examples:
        counts[example.label.value] += 1
    return counts


def load_intent_dataset(path: Path | str) -> tuple[IntentExample, ...]:
    """Read a JSONL or JSON dataset file into validated examples."""
    dataset_path = Path(path)
    if not dataset_path.is_file():
        raise DatasetError(f"dataset file not found: {dataset_path}")

    raw = dataset_path.read_text(encoding="utf-8").strip()
    if not raw:
        raise DatasetError(f"dataset file is empty: {dataset_path}")

    payloads: list[Any]
    if raw.startswith("["):
        try:
            payloads = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise DatasetError(f"dataset file is not valid JSON: {exc}") from exc
    else:
        payloads = []
        for number, line in enumerate(raw.splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            try:
                payloads.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise DatasetError(
                    f"dataset file line {number} is not valid JSON: {exc}"
                ) from exc

    if not isinstance(payloads, list):
        raise DatasetError("dataset must be a list of rows")

    examples = tuple(
        IntentExample.from_dict(payload, index=index)
        for index, payload in enumerate(payloads)
    )
    if not examples:
        raise DatasetError("dataset contains no rows")

    assert_no_label_conflicts(examples)
    return examples


def assert_no_label_conflicts(examples: Sequence[IntentExample]) -> None:
    """Reject the same utterance labelled with two different classes."""
    seen: dict[str, str] = {}
    for example in examples:
        key = normalize_text(example.text)
        previous = seen.get(key)
        if previous is not None and previous != example.label.value:
            raise DatasetLeakageError(
                "conflicting labels for the same utterance "
                f"({previous} vs {example.label.value}): {example.text!r}"
            )
        seen[key] = example.label.value


def find_cross_split_duplicates(splits: IntentSplits) -> list[tuple[str, str, str]]:
    """Utterances of at least :data:`LEAKAGE_MIN_TOKENS` tokens in two splits."""
    owners: dict[str, set[str]] = defaultdict(set)
    for name, examples in (
        ("train", splits.train),
        ("validation", splits.validation),
        ("test", splits.test),
    ):
        for example in examples:
            key = normalize_text(example.text)
            if len(key.split()) >= LEAKAGE_MIN_TOKENS:
                owners[key].add(name)
    return [
        (text, "|".join(sorted(names)), ",".join(sorted(names)))
        for text, names in sorted(owners.items())
        if len(names) > 1
    ]


def assert_no_split_leakage(splits: IntentSplits) -> None:
    """Fail when a meeting or a long utterance appears in two splits."""
    meeting_splits: dict[str, set[str]] = defaultdict(set)
    for name, examples in (
        ("train", splits.train),
        ("validation", splits.validation),
        ("test", splits.test),
    ):
        for example in examples:
            meeting_splits[example.meeting_id].add(name)

    shared = {meeting: names for meeting, names in meeting_splits.items() if len(names) > 1}
    if shared:
        detail = ", ".join(f"{meeting} in {sorted(names)}" for meeting, names in shared.items())
        raise DatasetLeakageError(f"meetings appear in more than one split: {detail}")

    duplicates = find_cross_split_duplicates(splits)
    if duplicates:
        text, first, second = duplicates[0]
        raise DatasetLeakageError(
            f"identical utterance in {first} and {second}: {text!r}"
        )


def split_intent_dataset(
    examples: Sequence[IntentExample],
    *,
    seed: int = 42,
    train_ratio: float = 0.7,
    validation_ratio: float = 0.15,
    test_ratio: float = 0.15,
) -> IntentSplits:
    """Split the dataset by whole meetings, reproducibly.

    Meetings (not utterances) are the unit of the split, so every utterance of
    a meeting stays on one side. Meetings are shuffled with ``seed`` and then
    assigned to the split that is furthest below its target size, which keeps
    the class mix of the real corpus instead of balancing it artificially.
    """
    total_ratio = train_ratio + validation_ratio + test_ratio
    if abs(total_ratio - 1.0) > 1e-6:
        raise ValueError("split ratios must add up to 1.0")
    if min(train_ratio, validation_ratio, test_ratio) <= 0:
        raise ValueError("every split ratio must be greater than zero")

    grouped: dict[str, list[IntentExample]] = defaultdict(list)
    for example in examples:
        grouped[example.meeting_id].append(example)

    meeting_ids = sorted(grouped)
    random.Random(seed).shuffle(meeting_ids)

    targets = {
        "train": train_ratio * len(examples),
        "validation": validation_ratio * len(examples),
        "test": test_ratio * len(examples),
    }
    sizes = {"train": 0, "validation": 0, "test": 0}
    assignment: dict[str, str] = {}

    # Largest meetings first: they decide the split sizes, and handling them
    # first keeps the remainder balanced.
    for meeting_id in sorted(meeting_ids, key=lambda item: (-len(grouped[item]), item)):
        split = min(targets, key=lambda name: (sizes[name] - targets[name], name))
        assignment[meeting_id] = split
        sizes[split] += len(grouped[meeting_id])

    buckets: dict[str, list[IntentExample]] = {"train": [], "validation": [], "test": []}
    for meeting_id, items in grouped.items():
        buckets[assignment[meeting_id]].extend(items)

    splits = IntentSplits(
        train=tuple(sorted(buckets["train"], key=_example_sort_key)),
        validation=tuple(sorted(buckets["validation"], key=_example_sort_key)),
        test=tuple(sorted(buckets["test"], key=_example_sort_key)),
        seed=seed,
    )
    assert_no_split_leakage(splits)
    return splits


def _example_sort_key(example: IntentExample) -> tuple[str, str]:
    return (example.meeting_id, example.text)
