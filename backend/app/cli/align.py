"""Align a transcript with speaker intervals and persist the result.

Usage (from ``backend/``)::

    # Recording already transcribed: writes data/recordings/<id>/aligned_transcript.json
    ./.venv/Scripts/python.exe -m app.cli.align --recording-id <id> --intervals turns.json

    # Explicit files: prints the aligned transcript, persists nothing
    ./.venv/Scripts/python.exe -m app.cli.align --transcription transcription.json --intervals turns.json

``turns.json`` is a list of ``{"speaker": "...", "start": 0.0, "end": 3.2}``
objects (``speaker_id``/``label`` and ``start_time``/``end_time`` also accepted),
or an object with a ``turns``/``intervals`` list.

Exit codes: 0 success, 1 alignment failed, 2 configuration/input problem.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.logging import configure_logging, stderr_stream
from app.domain.alignment import AlignmentOptions
from app.domain.serialization import to_jsonable
from app.domain.speakers import SpeakerInterval
from app.domain.transcript import TranscriptSegment
from app.repositories.alignments import LocalAlignmentRepository
from app.repositories.transcripts import LocalTranscriptRepository
from app.services.alignment import AlignmentService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli.align",
        description="Assign diarization speakers to transcript segments.",
    )
    parser.add_argument("--recording-id", help="Use the stored transcription and persist the result.")
    parser.add_argument("--transcription", type=Path, help="Path to a transcription.json.")
    parser.add_argument("--intervals", type=Path, required=True, help="Speaker intervals JSON.")
    parser.add_argument(
        "--min-coverage",
        type=float,
        default=0.5,
        help="Share of a segment that diarization must cover (default 0.5).",
    )
    parser.add_argument(
        "--ambiguity-margin",
        type=float,
        default=0.15,
        help="Required lead of the top speaker over the runner-up (default 0.15).",
    )
    parser.add_argument(
        "--no-words",
        action="store_true",
        help="Ignore word timestamps and align at segment level only.",
    )
    return parser


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_intervals(path: Path) -> tuple[SpeakerInterval, ...]:
    payload = _load_json(path)
    if isinstance(payload, dict):
        payload = payload.get("turns") or payload.get("intervals") or []
    if not isinstance(payload, list):
        raise ValueError("intervals file must contain a list of speaker turns")
    return tuple(SpeakerInterval.from_dict(turn) for turn in payload)


def _load_segments(path: Path) -> tuple[TranscriptSegment, ...]:
    payload = _load_json(path)
    segments = payload.get("segments") if isinstance(payload, dict) else payload
    if not isinstance(segments, list):
        raise ValueError("transcription file must contain a 'segments' list")
    return tuple(TranscriptSegment.from_dict(segment) for segment in segments)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    configure_logging(settings, stream=stderr_stream())

    options = AlignmentOptions(
        min_coverage=args.min_coverage,
        ambiguity_margin=args.ambiguity_margin,
        use_words=not args.no_words,
    )

    try:
        intervals = _load_intervals(args.intervals)
        if args.recording_id:
            stored = LocalTranscriptRepository(settings.recordings_dir).get(args.recording_id)
            if stored is None:
                print(
                    f"No transcription for recording {args.recording_id!r}; "
                    "run app.cli.transcribe first.",
                    file=sys.stderr,
                )
                return 2
            segments = tuple(
                TranscriptSegment.from_dict(item) for item in stored.get("segments", ())
            )
            outcome = AlignmentService(
                repository=LocalAlignmentRepository(settings.recordings_dir)
            ).align_recording(args.recording_id, segments, intervals, options=options)
            payload = outcome.to_dict()
        else:
            if not args.transcription:
                print("Provide either --recording-id or --transcription.", file=sys.stderr)
                return 2
            segments = _load_segments(args.transcription)
            transcript = AlignmentService().align(segments, intervals, options=options)
            payload = transcript.to_dict()
    except (OSError, ValueError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(to_jsonable(payload), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
