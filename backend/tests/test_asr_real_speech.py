"""Real inference on a short real recording.

The recording is synthesised with Windows SAPI (a real voice, real audio) and
transcribed by the tiny Faster-Whisper model on CPU. The model downloads once
into ``backend/data/models`` (git-ignored) and is cached for later runs.
Nothing here is mocked: the assertions cover the actual model output, and the
test skips only when speech synthesis or the model download is unavailable.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import huggingface_hub.utils as hf_utils
import pytest
import soundfile as sf
from app.core.config import BACKEND_DIR
from app.ml.asr import WhisperTranscriber
from app.ml.errors import ModelUnavailableError

from tests.asr_fakes import make_settings

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="SAPI speech synthesis requires Windows"
)

_SCRIPT = r"""
param([string]$outPath)
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voices = @($synth.GetInstalledVoices() | Where-Object { $_.Enabled })
if ($voices.Count -eq 0) { exit 3 }
$synth.SelectVoice($voices[0].VoiceInfo.Name)
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(
    16000,
    [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono)
$synth.SetOutputToWaveFile($outPath, $format)
$synth.Rate = -2
$synth.Speak("Hello. This is a short test recording for the meeting intelligence system. We review the quarterly budget and assign action items.")
$synth.Dispose()
"""


@pytest.fixture(scope="module")
def speech_sample(tmp_path_factory) -> Path:
    """A real 16 kHz mono recording of a real (synthesised) voice."""
    directory = tmp_path_factory.mktemp("asr-speech")
    wav = directory / "speech.wav"
    script = directory / "speak.ps1"
    script.write_text(_SCRIPT, encoding="utf-8")

    completed = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            "-OutPath",
            str(wav),
        ],
        capture_output=True,
        timeout=180,
    )
    if completed.returncode != 0 or not wav.is_file():
        pytest.skip(
            "Windows speech synthesis unavailable: "
            f"{completed.stderr.decode(errors='replace').strip()[:300]}"
        )

    info = sf.info(str(wav))
    assert (info.samplerate, info.channels) == (16_000, 1), "SAPI did not honour the format"
    assert info.frames / info.samplerate > 3.0, "sample too short for a meaningful test"

    yield wav

    # The model download opens a Hub HTTP session; close it while pytest's log
    # stream is still open so interpreter shutdown does not log to a closed file.
    # huggingface_hub 1.x exposes close_session(); 0.36.x (required by
    # transformers 4.57) renamed it to reset_sessions().
    close = getattr(hf_utils, "close_session", None) or getattr(hf_utils, "reset_sessions", None)
    if close is not None:
        close()


def test_transcribes_a_real_recording(speech_sample: Path) -> None:
    settings = make_settings(
        asr_model="tiny",
        asr_device="cpu",
        asr_compute_type="int8",
        asr_beam_size=5,
        asr_vad_filter=True,
        asr_cpu_threads=2,
        asr_local_files_only=False,
        model_cache_dir=str(BACKEND_DIR / "data" / "models"),
    )
    transcriber = WhisperTranscriber(settings)

    try:
        result = transcriber.transcribe(speech_sample)
    except ModelUnavailableError as exc:  # offline / first-download failure
        pytest.skip(f"tiny model unavailable: {exc}")

    assert result.segments, "expected at least one segment"
    assert result.text.strip(), "expected transcribed text"

    text = result.text.lower()
    assert any(word in text for word in ("meeting", "recording", "budget", "action", "hello", "test")), text

    starts = [segment.start_time for segment in result.segments]
    assert starts == sorted(starts)
    assert all(segment.end_time > segment.start_time for segment in result.segments)
    assert all(segment.start_time >= 0.0 for segment in result.segments)

    assert result.language.language is not None
    assert result.language.probability is None or 0.0 <= result.language.probability <= 1.0
    for segment in result.segments:
        assert segment.confidence is None or 0.0 <= segment.confidence <= 1.0

    assert result.metrics.inference_time_s > 0.0
    assert result.metrics.audio_duration_s > 3.0
    assert result.metrics.realtime_factor is not None and result.metrics.realtime_factor > 0.0
    assert result.model.model == "tiny"
    assert result.model.device == "cpu"

    # The model was loaded once and reused, not rebuilt per call.
    assert transcriber.registry.is_loaded is True
    assert transcriber.registry.load_count == 1
