"""Abstractive summariser tests (no model download).

The real checkpoint is only exercised by an end-to-end run; these cover the
contract the minutes generator relies on: the excerpt is what gets summarised,
the output respects the character budget, and resolution follows the settings.
"""

from __future__ import annotations

from app.core.config import Settings
from app.services.summarizer import (
    DEFAULT_MODEL,
    HuggingFaceSummarizer,
    resolve_summarizer,
)

PROMPT = (
    "Summarise this meeting excerpt in plain prose. Use only facts that appear "
    "in the excerpt. Return at most 120 characters.\n\n"
    "Speaker 1: We ship the beta on Friday.\n"
    "Speaker 2: I will send the release notes."
)


class _FakePipeline:
    def __init__(self, text: str = "  The team ships the beta on Friday.  ") -> None:
        self._text = text
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, text: str, **kwargs):
        self.calls.append((text, kwargs))
        return [{"summary_text": self._text}]


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, app_env="test", **overrides)


def test_only_the_excerpt_reaches_the_model() -> None:
    pipeline = _FakePipeline()
    summarizer = HuggingFaceSummarizer(pipeline=pipeline)

    summary = summarizer.summarize(PROMPT, max_chars=120)

    assert summary == "The team ships the beta on Friday."
    fed, kwargs = pipeline.calls[0]
    assert fed.startswith("Speaker 1: We ship the beta on Friday.")
    assert "Return at most" not in fed
    assert kwargs["do_sample"] is False
    # A 120-character budget is 30 tokens, floored at the generation minimum.
    assert 32 <= kwargs["max_length"] <= 256
    assert kwargs["min_length"] < kwargs["max_length"]


def test_speaker_labels_are_stripped_from_the_summary() -> None:
    summarizer = HuggingFaceSummarizer(
        pipeline=_FakePipeline("Speaker 1: We ship Friday.\nUnknown speaker: I will send notes.")
    )

    summary = summarizer.summarize(PROMPT, max_chars=200)

    assert summary == "We ship Friday. I will send notes."


def test_spaces_before_punctuation_are_closed_up() -> None:
    summarizer = HuggingFaceSummarizer(
        pipeline=_FakePipeline("Sarah will own the budget report by Friday .")
    )

    summary = summarizer.summarize(PROMPT, max_chars=200)

    assert summary == "Sarah will own the budget report by Friday."


def test_output_is_clamped_to_the_character_budget() -> None:
    summarizer = HuggingFaceSummarizer(pipeline=_FakePipeline("x" * 500))

    summary = summarizer.summarize(PROMPT, max_chars=40)

    assert len(summary) <= 40


def test_resolution_is_off_unless_abstractive_is_enabled() -> None:
    assert resolve_summarizer(_settings()) is None


def test_resolution_uses_the_default_model_when_none_is_configured() -> None:
    summarizer = resolve_summarizer(_settings(mom_abstractive=True))

    assert summarizer is not None
    assert summarizer.model == DEFAULT_MODEL


def test_resolution_honours_a_configured_model() -> None:
    summarizer = resolve_summarizer(
        _settings(mom_abstractive=True, mom_summarizer_model="facebook/bart-large-cnn")
    )

    assert summarizer is not None
    assert summarizer.model == "facebook/bart-large-cnn"
