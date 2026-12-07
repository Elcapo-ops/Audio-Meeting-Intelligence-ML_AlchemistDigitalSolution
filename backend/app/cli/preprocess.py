"""Run the ingestion + preprocessing pipeline on a local file.

Usage (from ``backend/``)::

    ./.venv/Scripts/python.exe -m app.cli.preprocess "C:\\path\\meeting.mp3"

Prints the structured result as JSON. Exit codes: 0 success, 1 rejected input,
2 configuration problem (e.g. FFmpeg missing).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.domain.serialization import to_jsonable
from app.ml.errors import AudioProcessingError, FFmpegNotFoundError
from app.services.ingestion import AudioIngestionService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli.preprocess",
        description="Validate, preserve and preprocess an MP3/WAV/M4A recording.",
    )
    parser.add_argument("source", type=Path, help="Path to the audio file.")
    parser.add_argument(
        "--mime",
        dest="declared_mime",
        default=None,
        help="Declared MIME type (default: not declared).",
    )
    parser.add_argument(
        "--recording-id",
        default=None,
        help="Explicit recording id (default: random hex).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    # Logs go to stderr so stdout stays a single machine-readable JSON object.
    configure_logging(settings, stream=sys.stderr)

    service = AudioIngestionService(settings)
    try:
        result = service.ingest_path(
            args.source,
            declared_mime_type=args.declared_mime,
            recording_id=args.recording_id,
        )
    except FFmpegNotFoundError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except AudioProcessingError as exc:
        print(f"Rejected: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(to_jsonable(result.to_dict()), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
