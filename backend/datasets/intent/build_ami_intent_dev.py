"""Regenerate ``ami_intent_dev.jsonl`` from the tracked hand-label map.

The hand-assigned labels live in ``ami_intent_labels.tsv`` (one row per
utterance: ``example_id<TAB>label``).  This script joins that map with the
fetched candidate pool ``ami_candidates.tsv`` and writes the JSONL dataset in
the exact same order and byte format, so the dataset can always be rebuilt
from the tracked sources.

Usage::

    python datasets/intent/build_ami_intent_dev.py

The script is deterministic: running it on an unchanged label map reproduces
``ami_intent_dev.jsonl`` byte for byte.  It fails loudly when the label map
and the candidate pool disagree, or when a label is not one of the classes the
model is trained on.
"""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND_ROOT = HERE.parents[1]
CANDIDATES_PATH = HERE / "ami_candidates.tsv"
LABELS_PATH = HERE / "ami_intent_labels.tsv"
OUTPUT_PATH = HERE / "ami_intent_dev.jsonl"


def supported_labels() -> tuple[str, ...]:
    """The label values the app can train on, taken from the domain model."""
    if str(BACKEND_ROOT) not in sys.path:
        sys.path.insert(0, str(BACKEND_ROOT))
    from app.domain.intent import IntentLabel

    return tuple(label.value for label in IntentLabel)


def load_candidates() -> dict[str, dict[str, str]]:
    """Return ``{example_id: candidate row}`` for the fetched candidate pool."""
    with CANDIDATES_PATH.open(encoding="utf-8", newline="") as handle:
        rows = csv.DictReader(handle, delimiter="\t")
        return {f"{row['meeting_id']}:{row['row_idx']}": row for row in rows}


def load_labels(valid_labels: tuple[str, ...]) -> dict[str, str]:
    """Return ``{example_id: label}`` for the hand-assigned label map."""
    labels: dict[str, str] = {}
    with LABELS_PATH.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t")
        header = next(reader)
        if header != ["example_id", "label"]:
            raise ValueError(f"Unexpected label map header: {header}")
        for row in reader:
            if len(row) != 2:
                raise ValueError(f"Malformed label map row {reader.line_num}: {row}")
            example_id, label = row
            if label not in valid_labels:
                raise ValueError(f"Unknown label {label!r} for {example_id}")
            if example_id in labels:
                raise ValueError(f"Duplicate label map row for {example_id}")
            labels[example_id] = label
    return labels


def build_dataset(valid_labels: tuple[str, ...]) -> list[dict[str, str]]:
    """Join the candidate pool with the label map, in candidate-pool order."""
    labels = load_labels(valid_labels)
    candidates = load_candidates()

    missing = [example_id for example_id in candidates if example_id not in labels]
    unknown = [example_id for example_id in labels if example_id not in candidates]
    if missing:
        raise ValueError(f"Label map is missing {len(missing)} candidates, e.g. {missing[:3]}")
    if unknown:
        raise ValueError(f"Label map has {len(unknown)} unknown ids, e.g. {unknown[:3]}")

    return [
        {
            "text": candidate["text"],
            "label": labels[example_id],
            "meeting_id": candidate["meeting_id"],
            "source": "ami",
            "example_id": example_id,
        }
        for example_id, candidate in candidates.items()
    ]


def write_dataset(dataset: list[dict[str, str]]) -> None:
    """Write the dataset as JSON Lines, one object per line."""
    with OUTPUT_PATH.open("w", encoding="utf-8", newline="\n") as handle:
        for row in dataset:
            handle.write(json.dumps(row) + "\n")


def main() -> None:
    valid_labels = supported_labels()
    dataset = build_dataset(valid_labels)
    write_dataset(dataset)
    counts = Counter(row["label"] for row in dataset)
    print(f"wrote {len(dataset)} rows to {OUTPUT_PATH}")
    for label in valid_labels:
        print(f"  {label}: {counts.get(label, 0)}")


if __name__ == "__main__":
    main()
