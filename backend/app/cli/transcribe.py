"""Transcribe a preprocessed recording.

Usage (from ``backend/``)::

    # A recording already ingested into the store
    ./.venv/Scripts/python.exe -m app.cli.transcribe --recording-id <id>

    # Any 16 kHz mono WAV (no persistence)
    ./.venv/Scripts/python.exe -m app.cli.transcribe --audio data/recordings/<id>/processed/audio.wav

Prints the transcript as JSON on stdout; logs go to stderr. Exit codes:
0 success, 1 transcription failed, 2 configuration/model problem.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.domain.serialization import to_jsonable
from app.ml.asr import WhisperTranscriber
from app.ml.errors import ASRError, ModelUnavailableError
from app.services.transcription import TranscriptionService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli.transcribe",
        description="Transcribe a preprocessed 16 kHz mono recording with Faster-Whisper.",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--recording-id", help="Recording already stored by the ingestion step.")
    source.add_argument("--audio", type=Path, help="Path to a preprocessed 16 kHz mono WAV.")
    parser.add_argument(
        "--language",
        default=None,
        help="Force a language (e.g. 'en'); default: detect from the audio.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    # Logs go to stderr so stdout stays a single machine-readable JSON object.
    configure_logging(settings, stream=sys.stderr)

    try:
        if args.recording_id:
            outcome = TranscriptionService(settings).transcribe_recording(
                args.recording_id, language=args.language
            )
            payload = outcome.to_dict()
        else:
            result = WhisperTranscriber(settings).transcribe(
                args.audio, language=args.language
            )
            payload = result.to_dict()
    except ModelUnavailableError as exc:
        print(f"Model error: {exc}", file=sys.stderr)
        return 2
    except ASRError as exc:
        print(f"Failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(to_jsonable(payload), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
