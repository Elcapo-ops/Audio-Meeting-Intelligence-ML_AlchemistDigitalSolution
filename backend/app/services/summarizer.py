"""Abstractive summariser backed by a local Hugging Face sequence-to-sequence model.

The minutes generator accepts any object with
``summarize(prompt, *, max_chars) -> str`` (see
:class:`app.services.mom.AbstractiveSummarizer`). This module supplies the
production implementation: the ``transformers`` summarisation pipeline running a
BART-family checkpoint, loaded lazily on first use so importing the API never
pulls torch into the request process.

The generator's prompt is written for instruction-following models, so only the
excerpt (everything after the first blank line) is given to a seq2seq model;
feeding it the instructions would put them in the summary.
"""

from __future__ import annotations

import re
from typing import Any

import structlog

from app.core.errors import ConfigurationError

_log = structlog.get_logger("app.services.summarizer")

#: Small BART checkpoint: a few seconds per excerpt on CPU.
DEFAULT_MODEL = "sshleifer/distilbart-cnn-12-6"

_SPEAKER_PREFIX = re.compile(r"(?im)^\s*(?:speaker\s*\d+|unknown speaker)\s*:\s*")


class HuggingFaceSummarizer:
    """Rewrite meeting excerpts with a pretrained summarisation checkpoint.

    ``pipeline`` is injectable for tests; production callers leave it unset and
    the model is loaded on the first summary.
    """

    def __init__(
        self,
        *,
        model: str = DEFAULT_MODEL,
        device: str = "cpu",
        max_input_chars: int = 1800,
        pipeline: Any | None = None,
    ) -> None:
        self._model = model
        self._device = device
        self._max_input_chars = max_input_chars
        self._pipeline = pipeline

    @property
    def model(self) -> str:
        return self._model

    def _pipeline_or_load(self) -> Any:
        if self._pipeline is None:
            try:
                from transformers import pipeline as build_pipeline
            except ImportError as exc:  # pragma: no cover - dependency guard
                raise ConfigurationError(
                    "transformers is not installed; install requirements-ml.txt."
                ) from exc
            _log.info("summarizer.loading", model=self._model, device=self._device)
            self._pipeline = build_pipeline(
                "summarization", model=self._model, device=self._device
            )
        return self._pipeline

    @staticmethod
    def excerpt(prompt: str) -> str:
        """The transcript excerpt, without the instruction paragraph."""
        return prompt.split("\n\n", 1)[-1].strip()

    def summarize(self, prompt: str, *, max_chars: int) -> str:
        excerpt = self.excerpt(prompt)[-self._max_input_chars :]
        if not excerpt:
            return ""
        # ~four characters per token. The generation budget is also capped by the
        # input length: asking for 256 tokens from a 40-token excerpt makes a
        # seq2seq model pad the summary with invented detail, which the minutes
        # grounding check then rejects.
        input_tokens = max(1, len(excerpt) // 4)
        max_tokens = max(32, min(256, max_chars // 4, input_tokens))
        min_tokens = max(12, min(32, max_tokens // 3))
        output = self._pipeline_or_load()(
            excerpt,
            max_length=max_tokens,
            min_length=min_tokens,
            do_sample=False,
            truncation=True,
        )
        text = (output[0]["summary_text"] if output else "").strip()
        # The excerpt is labelled per speaker, so a seq2seq model often echoes
        # "Speaker 1:" into the summary; the minutes document adds speakers
        # itself, so drop the prefixes and collapse the whitespace.
        text = _SPEAKER_PREFIX.sub("", text)
        text = re.sub(r"\s+", " ", text)
        # BART emits a space before sentence punctuation ("Friday .").
        text = re.sub(r"\s+([.,;:!?])", r"\1", text).strip()
        return text[:max_chars].strip()


def resolve_summarizer(settings: Any) -> HuggingFaceSummarizer | None:
    """Build the configured summariser, or ``None`` when abstractive is off.

    ``SAMCI_MOM_ABSTRACTIVE=true`` without a model id uses
    :data:`DEFAULT_MODEL`, so enabling the feature never needs two settings.
    """
    if not settings.mom_abstractive:
        return None
    model = (settings.mom_summarizer_model or "").strip() or DEFAULT_MODEL
    return HuggingFaceSummarizer(model=model, device=settings.mom_summarizer_device)
