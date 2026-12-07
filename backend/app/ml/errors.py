"""Audio-processing failures.

Deliberately plain exceptions: the ML layer must not import the HTTP layer. The
service layer decides how each failure surfaces (4xx, job failure, CLI message).
Every message is safe to show a client.
"""

from __future__ import annotations


class AudioProcessingError(Exception):
    """Base class for expected audio failures."""


class FFmpegNotFoundError(AudioProcessingError):
    """FFmpeg/ffprobe could not be located on this machine."""


class UnsupportedAudioFormatError(AudioProcessingError):
    """The file is not one of the supported audio formats."""


class AudioTooLargeError(AudioProcessingError):
    """The file exceeds the configured upload limit."""


class CorruptedAudioError(AudioProcessingError):
    """The file claims to be audio but cannot be decoded."""


class EmptyAudioError(AudioProcessingError):
    """The recording contains no usable signal."""


class AudioTooShortError(AudioProcessingError):
    """The recording is too short to be processed."""


class PreprocessingError(AudioProcessingError):
    """A processing step failed (FFmpeg error, timeout, unreadable output)."""


class ASRError(Exception):
    """Base class for expected transcription failures.

    Plain exception on purpose: the ML layer must not import the HTTP layer, and
    the service/CLI decide how a failure surfaces.
    """


class ModelUnavailableError(ASRError):
    """The Whisper model could not be downloaded, loaded or initialised."""


class InvalidAudioInputError(ASRError):
    """The input is not a preprocessed 16 kHz mono WAV."""


class TranscriptionFailedError(ASRError):
    """Inference started but failed."""


class EmptyTranscriptError(ASRError):
    """The model produced no segments for the recording."""
