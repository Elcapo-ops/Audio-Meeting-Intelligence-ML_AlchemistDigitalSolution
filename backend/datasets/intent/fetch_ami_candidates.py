"""Fetch AMI Meeting Corpus transcript candidates for intent labelling.

The AMI corpus is distributed on Hugging Face as ``edinburghcstr/ami`` under
CC BY 4.0 (not gated).  The dataset rows contain the meeting transcript text
plus meeting/speaker metadata; the audio columns are large, so this script
reads the public datasets-server ``rows`` API and keeps only the text fields.

    python datasets/intent/fetch_ami_candidates.py --out /tmp/ami_candidates.tsv

The output is a TSV candidate pool that a human annotator labels by hand; it
is not training data on its own.  Rows are sampled with a stride so that many
different meetings are represented, and at most ``--per-meeting`` sentences are
kept from any single meeting.
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://datasets-server.huggingface.co/rows"
DATASET = "edinburghcstr/ami"
CONFIG = "ihm"
SPLIT_STRIDES = {"train": 4000, "validation": 1500, "test": 1500}
SPLIT_SIZES = {"train": 108502, "validation": 13098, "test": 12643}


def fetch_rows(split: str, offset: int, length: int = 100) -> list[dict]:
    query = urllib.parse.urlencode(
        {
            "dataset": DATASET,
            "config": CONFIG,
            "split": split,
            "offset": offset,
            "length": length,
        }
    )
    request = urllib.request.Request(
        f"{API}?{query}",
        headers={"User-Agent": "samci-intent-dataset/1.0"},
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                payload = json.loads(response.read().decode("utf-8"))
            return payload.get("rows", [])
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            if attempt == 3:
                print(f"skip {split}@{offset}: {type(exc).__name__}: {exc}")
                return []
            time.sleep(2 * (attempt + 1))
    return []


def clean(text: str) -> str:
    return " ".join(text.split())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--per-meeting", type=int, default=12)
    args = parser.parse_args()

    per_meeting: dict[tuple[str, str], int] = {}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    written = 0

    # Written incrementally: the rows API is slow and a partial pool is still
    # usable, so an interrupted run keeps whatever it already fetched.
    with args.out.open("w", encoding="utf-8") as handle:
        handle.write("row_idx\tsplit\tmeeting_id\tspeaker_id\ttext\n")
        for split, stride in SPLIT_STRIDES.items():
            size = SPLIT_SIZES[split]
            for offset in range(0, size, stride):
                for entry in fetch_rows(split, offset):
                    row = entry.get("row", {})
                    text = clean(str(row.get("text", "")))
                    words = text.split()
                    # Keep sentence-like utterances only; AMI also contains very
                    # short fragments and long run-ons that are hard to label.
                    if not 4 <= len(words) <= 28:
                        continue
                    meeting = str(row.get("meeting_id", ""))
                    key = (split, meeting)
                    if per_meeting.get(key, 0) >= args.per_meeting:
                        continue
                    per_meeting[key] = per_meeting.get(key, 0) + 1
                    speaker = str(row.get("speaker_id", ""))
                    handle.write(
                        "\t".join(
                            [
                                str(entry.get("row_idx", "")),
                                split,
                                meeting,
                                speaker,
                                text.replace("\t", " "),
                            ]
                        )
                        + "\n"
                    )
                    written += 1
                handle.flush()
                time.sleep(0.2)

    meetings = {key[1] for key in per_meeting}
    print(
        f"wrote {written} candidates from {len(meetings)} meetings "
        f"({len(per_meeting)} split/meeting groups) to {args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
