"""Minutes-of-Meeting generation.

Pipeline::

    aligned transcript + intent labels + sentiment
        -> extractive selection (decisions, action items, questions, points)
        -> optional abstractive summary, grounded against the transcript
        -> Pydantic validation
        -> Supabase (or local JSON) persistence

Accuracy rules enforced here, not left to a prompt:

* every decision, action item, discussion point, question and follow-up is a
  verbatim (whitespace-normalised) copy of one transcript segment and carries
  that segment's id, so the document can be audited against the transcript;
* an owner is only set when the commitment is first-person and the segment has
  a speaker label, a deadline only when the text contains an explicit date
  phrase, and neither is ever synthesised;
* the optional abstractive summary is rejected and replaced by the extractive
  one when it introduces a number or a word that is not in the excerpt it was
  given;
* long transcripts are chunked; selection is capped per chunk first so one
  dense section cannot crowd out the rest of the meeting.
"""

from __future__ import annotations

import re
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import structlog

from app.core.config import Settings, get_settings
from app.domain.intent import IntentLabel
from app.domain.mom import MOM_SCHEMA_VERSION, MomConfig, MomInput, MomSegment
from app.services.summarizer import resolve_summarizer
from app.repositories.minutes import (
    MinutesPersistenceError,
    MinutesRepository,
    SavedMinutes,
    resolve_minutes_repository,
)
from app.schemas.mom import (
    ActionItem,
    Decision,
    DiscussionPoint,
    ExecutiveSummary,
    FollowUpRecommendation,
    MeetingOverview,
    MinutesOfMeeting,
    QuestionOrBlocker,
    SentimentBreakdown,
    SourceCoverage,
    UnresolvedIssue,
    validate_minutes,
)

_log = structlog.get_logger("app.services.mom")

_WORD = re.compile(r"[A-Za-z0-9']+")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_WHITESPACE = re.compile(r"\s+")

#: Function words dropped before comparing/ranking utterances.
_STOPWORDS = frozenset(
    """
    A AN THE AND OR BUT SO IF THEN THAN THAT THIS THESE THOSE IT ITS ITSELF
    IS ARE WAS WERE BE BEEN BEING AM DO DOES DID DONE HAVE HAS HAD HAVING
    WE YOU I HE SHE THEY THEM US OUR YOUR THEIR MY ME HIM HER
    OF IN ON AT TO FOR WITH FROM BY AS ABOUT INTO OVER UNDER AGAIN
    LIKE JUST REALLY VERY CAN COULD WOULD SHOULD WILL SHALL MAY MIGHT MUST
    NOT NO YES YEAH OK OKAY UM UH ER ERM AH HMM MM RIGHT WELL ALSO TOO
    GET GOT GOING GONNA WANNA WANT KNOW THINK MEAN SAY SAID THING THINGS
    STUFF KIND SORT BIT LOT HERE THERE NOW THEN WHEN WHAT WHICH WHO WHOM
    WHOSE WHY HOW ALL ANY SOME MORE MOST MUCH MANY OTHER ANOTHER ONE
    LET LETS I'LL I'M I'VE I'D YOU'LL WE'LL WE'RE THAT'S THERE'S
    """.split()  # noqa: SIM905 - one word list reads better than a huge literal
)

#: A question either carries a question mark or starts with an interrogative.
_QUESTION_START = re.compile(
    r"^(?:(?:SO|OK|OKAY|WELL|UM|UH|AND|BUT|NOW|THEN|ALSO)\s+)*"
    r"(?:CAN|COULD|WOULD|SHOULD|DO|DOES|DID|IS|ARE|WAS|WERE|WILL|SHALL|"
    r"WHO|WHAT|WHEN|WHERE|WHY|HOW|WHICH|WHOSE|HAVE|HAS|ISN'T|AREN'T|"
    r"DON'T|DOESN'T|DIDN'T|WON'T)\b"
)
_QUESTION_PHRASE = re.compile(r"\b(?:HOW ABOUT|WHAT ABOUT|ANY QUESTIONS|ANY IDEAS)\b")

#: A suggestion is hedged ("maybe we could") - never a commitment on its own.
_SUGGESTION = re.compile(
    r"\b(?:MAYBE WE COULD|MAYBE WE SHOULD|MAYBE WE CAN|WE COULD|WE SHOULD|"
    r"COULD WE|SHOULD WE|IT WOULD BE (?:GOOD|NICE|USEFUL|BETTER)|WE MIGHT|"
    r"PERHAPS WE|I SUGGEST|LET'S CONSIDER|WHAT IF WE|WE NEED TO CONSIDER)\b"
)

#: First-person commitments: the only case where the speaker is the owner.
_FIRST_PERSON = re.compile(
    r"\b(?:I'LL|I WILL|I'M GOING TO|I AM GOING TO|I'M GONNA|I CAN|LET ME)\b"
)

#: Deadlines need an explicit date phrase; a bare weekday is too ambiguous.
_DEADLINE_WITH_PREFIX = re.compile(
    r"\b(?:BY|BEFORE|UNTIL|ON)\s+("
    r"MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY|"
    r"TOMORROW|TONIGHT|TODAY|"
    r"NEXT\s+WEEK|NEXT\s+MONTH|NEXT\s+QUARTER|"
    r"END\s+OF\s+(?:THE\s+)?(?:DAY|WEEK|MONTH|QUARTER)|"
    r"\d{1,2}(?::\d{2})?\s*(?:A\.?M\.?|P\.?M\.?)|"
    r"\d{1,2}(?:ST|ND|RD|TH)"
    r")\b"
)
_DEADLINE_BARE = re.compile(
    r"\b(?:TOMORROW|TONIGHT|TODAY|NEXT\s+WEEK|NEXT\s+MONTH|NEXT\s+QUARTER)\b"
)

#: Words a summary may add without making a factual claim (connective framing).
#: Anything else must appear in the excerpt it summarises.
_SUMMARY_ALLOWED = frozenset(
    """
    THE A AN AND OR BUT SO ALSO WITH WITHIN FROM FOR TO OF IN ON AT BY AS IS
    ARE WAS WERE BE BEEN THIS THAT THESE THOSE IT ITS THEIR OUR YOUR HIS HER
    THEY WE YOU I HE SHE MEETING MEETINGS TEAM PARTICIPANTS SPEAKERS SPEAKER
    SEGMENTS TRANSCRIPT DISCUSSION DISCUSSED DISCUSSIONS DECISION DECISIONS
    ACTION ACTIONS ITEM ITEMS QUESTION QUESTIONS BLOCKER BLOCKERS OPEN
    UNRESOLVED ISSUE ISSUES FOLLOW UPS SUGGESTION SUGGESTIONS RECOMMENDATION
    RECOMMENDATIONS SUMMARY OVERALL KEY POINTS POINT REVIEWED COVERED COVER
    TOTAL RECORDED IDENTIFIED REMAIN REMAINS REMAINED INCLUDING INCLUDES
    INCLUDED NO NOT NONE THERE HERE ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT
    NINE TEN MANY MOST SOME ANY ALL MORE LESS THAN THEN WHILE DURING AFTER
    BEFORE AGAIN FURTHER FURTHERMORE HOWEVER THEREFORE WHEREAS GIVEN BASED
    REGARDING CONCERNING ADDITIONALLY FINALLY FIRSTLY SECONDLY NEXT LAST
    MEANWHILE INSTEAD ALTHOUGH THOUGH SINCE BECAUSE IF WHEN WHERE WHICH WHO
    WHOM WHOSE WHAT WHY HOW CAN COULD WOULD SHOULD WILL SHALL MAY MIGHT MUST
    HAVE HAS HAD DO DOES DID DONE GET GOT MADE MAKE MAKING USE USED USING
    NEED NEEDS NEEDED REQUIRE REQUIRES REQUIRED
    """.split()  # noqa: SIM905 - one word list reads better than a huge literal
)


class MomGenerationError(Exception):
    """The document could not be generated."""


class MomValidationError(MomGenerationError):
    """Generated output violated the grounding rules."""


class AbstractiveSummarizer(Protocol):
    """A rewriting model, e.g. an LLM call.

    ``summarize`` receives the prompt (instructions plus excerpt) and the
    maximum number of characters it may return. Whatever it returns is checked
    against the excerpt; ungrounded output is discarded.
    """

    def summarize(self, prompt: str, *, max_chars: int) -> str: ...


@dataclass(frozen=True, slots=True)
class MomOutcome:
    """A generated document and where it was persisted."""

    minutes: MinutesOfMeeting
    saved: SavedMinutes

    def to_dict(self) -> dict[str, Any]:
        return {
            "minutes": self.minutes.model_dump(mode="json"),
            "saved": self.saved.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class _Unit:
    """One normalised transcript segment with its token set."""

    index: int
    segment: MomSegment
    text: str
    tokens: frozenset[str]

    @property
    def segment_id(self) -> str:
        return self.segment.segment_id

    @property
    def intent(self) -> IntentLabel | None:
        return self.segment.intent_label


def _normalise(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def _tokens(text: str) -> frozenset[str]:
    return frozenset(_WORD.findall(text.upper()))


def _content_tokens(text: str) -> frozenset[str]:
    """Content words: no stopwords, no one/two-letter noise, numbers kept."""
    return frozenset(
        token
        for token in _tokens(text)
        if token not in _STOPWORDS and (len(token) > 2 or token.isdigit())
    )


def _similarity(first: frozenset[str], second: frozenset[str]) -> float:
    if not first or not second:
        return 0.0
    return len(first & second) / len(first | second)


def is_question(text: str) -> bool:
    """True for an explicit interrogative (question mark or opening wh-word)."""
    cleaned = _normalise(text).upper()
    if not cleaned:
        return False
    return (
        cleaned.endswith("?")
        or bool(_QUESTION_START.match(cleaned))
        or bool(_QUESTION_PHRASE.search(cleaned))
    )


def _is_suggestion(text: str) -> bool:
    return bool(_SUGGESTION.search(_normalise(text).upper()))


def _deadline(text: str) -> str | None:
    """Return the deadline phrase exactly as stated, or ``None``."""
    cleaned = _normalise(text).upper()
    match = _DEADLINE_WITH_PREFIX.search(cleaned) or _DEADLINE_BARE.search(cleaned)
    return match.group(0) if match else None


def _as_sentence(text: str) -> str:
    """Add terminal punctuation when composing prose; the item texts stay verbatim."""
    if text.endswith((".", "?", "!")):
        return text
    return f"{text}?" if is_question(text) else f"{text}."


def _chunk_units(units: Sequence[_Unit], max_chars: int) -> list[list[_Unit]]:
    """Split sequential units into chunks of at most ``max_chars`` characters."""
    chunks: list[list[_Unit]] = []
    current: list[_Unit] = []
    size = 0
    for unit in units:
        length = len(unit.text) + 1
        if current and size + length > max_chars:
            chunks.append(current)
            current = []
            size = 0
        current.append(unit)
        size += length
    if current:
        chunks.append(current)
    return chunks or [[]]


def _dedupe_similar(units: Iterable[_Unit], threshold: float) -> list[_Unit]:
    kept: list[_Unit] = []
    for unit in units:
        if any(_similarity(unit.tokens, other.tokens) >= threshold for other in kept):
            continue
        kept.append(unit)
    return kept


def _unique_by_text(units: Iterable[_Unit]) -> list[_Unit]:
    seen: set[str] = set()
    kept: list[_Unit] = []
    for unit in units:
        key = unit.text.casefold()
        if key in seen:
            continue
        seen.add(key)
        kept.append(unit)
    return kept


def _rank_with_chunk_quota(
    units: Sequence[_Unit],
    *,
    limit: int,
    chunk_of: dict[int, int],
    chunk_count: int,
) -> list[_Unit]:
    """Most informative units, capped per chunk first, returned chronologically."""
    if limit < 1 or not units:
        return []
    ranked = sorted(units, key=lambda unit: (-len(unit.tokens), unit.index))
    per_chunk = max(1, limit // max(1, chunk_count))
    chosen: list[_Unit] = []
    used: Counter[int] = Counter()

    for unit in ranked:
        chunk = chunk_of.get(unit.index, 0)
        if used[chunk] >= per_chunk:
            continue
        chosen.append(unit)
        used[chunk] += 1
        if len(chosen) >= limit:
            break

    if len(chosen) < limit:
        chosen_ids = {unit.index for unit in chosen}
        for unit in ranked:
            if unit.index in chosen_ids:
                continue
            chosen.append(unit)
            chosen_ids.add(unit.index)
            if len(chosen) >= limit:
                break

    return sorted(chosen, key=lambda unit: unit.index)


def _grounded(summary: str, excerpt: str) -> bool:
    """True when every number and every content word came from the excerpt.

    Names, dates and figures invented by a summarizer fail this check; the
    caller then falls back to the extractive summary.
    """
    source_tokens = _tokens(excerpt)
    source_numbers = set(_NUMBER.findall(excerpt))
    if any(number not in source_numbers for number in _NUMBER.findall(summary)):
        return False

    for token in _tokens(summary):
        if token.isdigit():
            continue
        if token in source_tokens or token in _SUMMARY_ALLOWED:
            continue
        return False
    return True


class MomService:
    """Builds, validates and persists the Minutes of Meeting."""

    def __init__(
        self,
        *,
        config: MomConfig | None = None,
        summarizer: AbstractiveSummarizer | None = None,
        repository: MinutesRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._config = config or MomConfig()
        if self._config.abstractive and summarizer is None:
            raise ValueError(
                "abstractive summarisation is enabled but no summarizer was provided; "
                "pass summarizer=... or leave abstractive disabled"
            )
        self._summarizer = summarizer
        self._repository = repository
        self._clock = clock or (lambda: datetime.now(UTC))

    @classmethod
    def from_settings(
        cls,
        settings: Settings | None = None,
        *,
        summarizer: AbstractiveSummarizer | None = None,
        repository: MinutesRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> MomService:
        settings = settings or get_settings()
        config = MomConfig(
            max_chunk_chars=settings.mom_max_chunk_chars,
            abstractive=settings.mom_abstractive,
        )
        if summarizer is None:
            # Local seq2seq summariser when abstractive is enabled; the model is
            # only loaded when the first summary is generated.
            summarizer = resolve_summarizer(settings)
        if repository is None:
            repository = resolve_minutes_repository(settings)
        return cls(
            config=config,
            summarizer=summarizer,
            repository=repository,
            clock=clock,
        )

    # -- public API --------------------------------------------------------

    def generate(self, mom_input: MomInput) -> MinutesOfMeeting:
        """Build the document; never writes to the repository."""
        started = time.perf_counter()
        units = self._units(mom_input)
        chunks = _chunk_units(units, self._config.max_chunk_chars)
        chunk_of = {
            unit.index: chunk_index
            for chunk_index, chunk in enumerate(chunks)
            for unit in chunk
        }
        warnings: list[str] = []
        if not units:
            warnings.append("no transcript segments were provided")

        decisions = self._decisions(units)
        action_items = self._action_items(units)
        questions = self._questions(units)
        follow_up_units = self._follow_up_units(units)
        follow_ups = [
            FollowUpRecommendation(
                recommendation=unit.text,
                speaker=unit.segment.speaker,
                source_segment_ids=[unit.segment_id],
                # Intent confidence says nothing about "is a suggestion"; null.
                confidence=None,
            )
            for unit in follow_up_units
        ]
        unresolved = self._unresolved(units, questions)
        discussion = self._discussion(
            units,
            exclude={unit.index for unit in follow_up_units},
            chunk_of=chunk_of,
            chunk_count=len(chunks),
        )
        summary, method, summary_ids, summary_warnings = self._summary(
            units,
            chunks=chunks,
            decision_count=len(decisions),
            action_count=len(action_items),
            question_count=len(questions),
        )
        warnings.extend(summary_warnings)

        overview = self._overview(
            mom_input,
            units,
            decisions=len(decisions),
            action_items=len(action_items),
            questions=len(questions),
            unresolved=len(unresolved),
        )
        mom = MinutesOfMeeting(
            schema_version=MOM_SCHEMA_VERSION,
            meeting_id=mom_input.meeting_id,
            generated_at=self._clock(),
            overview=overview,
            executive_summary=ExecutiveSummary(
                text=summary, method=method, source_segment_ids=summary_ids
            ),
            discussion_points=discussion,
            decisions=decisions,
            action_items=action_items,
            questions=questions,
            unresolved_issues=unresolved,
            follow_up_recommendations=follow_ups,
            coverage=SourceCoverage(
                segment_count=len(units),
                intent_annotated_segments=sum(
                    1 for unit in units if unit.intent is not None
                ),
                sentiment_annotated_segments=sum(
                    1 for unit in units if unit.segment.sentiment is not None
                ),
                chunk_count=len(chunks),
                abstractive_used=method == "abstractive",
            ),
            warnings=warnings,
        )
        validated = self._validate(mom, units)
        _log.info(
            "mom.generated",
            meeting_id=mom_input.meeting_id,
            segments=len(units),
            chunks=len(chunks),
            decisions=len(decisions),
            action_items=len(action_items),
            questions=len(questions),
            unresolved=len(unresolved),
            method=method,
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        return validated

    def generate_and_save(self, mom_input: MomInput) -> MomOutcome:
        """Generate and persist the document (Supabase when configured)."""
        if not mom_input.meeting_id:
            raise ValueError("minutes of meeting need a meeting_id before they can be saved")
        if self._repository is None:
            raise MinutesPersistenceError("no minutes repository is configured")

        minutes = self.generate(mom_input)
        saved = self._repository.save(
            mom_input.meeting_id, minutes.model_dump(mode="json")
        )
        return MomOutcome(minutes=minutes, saved=saved)

    # -- extraction --------------------------------------------------------

    def _units(self, mom_input: MomInput) -> list[_Unit]:
        units: list[_Unit] = []
        for index, segment in enumerate(mom_input.segments):
            text = _normalise(segment.text)
            if not text:
                continue
            units.append(_Unit(index=index, segment=segment, text=text, tokens=_tokens(text)))
        return units

    def _decisions(self, units: Sequence[_Unit]) -> list[Decision]:
        chosen = _unique_by_text(
            unit for unit in units if unit.intent is IntentLabel.KEY_DECISION
        )
        return [
            Decision(
                decision=unit.text,
                speaker=unit.segment.speaker,
                source_segment_ids=[unit.segment_id],
            )
            for unit in chosen[: self._config.max_decisions]
        ]

    def _action_items(self, units: Sequence[_Unit]) -> list[ActionItem]:
        chosen = _unique_by_text(
            unit for unit in units if unit.intent is IntentLabel.ACTION_ITEM
        )
        items: list[ActionItem] = []
        for unit in chosen[: self._config.max_action_items]:
            items.append(
                ActionItem(
                    task=unit.text,
                    owner=self._owner(unit),
                    deadline=_deadline(unit.text),
                    source_segment_ids=[unit.segment_id],
                    confidence=unit.segment.intent_confidence,
                    status="pending",
                )
            )
        return items

    def _owner(self, unit: _Unit) -> str | None:
        """Owner only for a first-person commitment with a known speaker."""
        if not _FIRST_PERSON.search(unit.text.upper()):
            return None
        speaker = (unit.segment.speaker or "").strip()
        return speaker or None

    def _questions(self, units: Sequence[_Unit]) -> list[QuestionOrBlocker]:
        chosen = _unique_by_text(
            unit for unit in units if unit.intent is IntentLabel.QUESTION_BLOCKER
        )
        return [
            QuestionOrBlocker(
                text=unit.text,
                kind="question" if is_question(unit.text) else "blocker",
                speaker=unit.segment.speaker,
                source_segment_ids=[unit.segment_id],
            )
            for unit in chosen[: self._config.max_questions]
        ]

    def _unresolved(
        self, units: Sequence[_Unit], questions: Sequence[QuestionOrBlocker]
    ) -> list[UnresolvedIssue]:
        """Questions/blockers with no later decision or action that overlaps them.

        "Overlap" means at least ``resolution_overlap_tokens`` shared content
        tokens. It is a conservative heuristic: a false negative only lists an
        issue that may have been addressed, never the reverse, and no text is
        generated for the issue.
        """
        by_id = {unit.segment_id: unit for unit in units}
        candidates = [
            unit
            for unit in units
            if unit.intent in (IntentLabel.KEY_DECISION, IntentLabel.ACTION_ITEM)
        ]

        unresolved: list[UnresolvedIssue] = []
        seen: set[str] = set()
        for question in questions:
            unit = by_id.get(question.source_segment_ids[0])
            if unit is None or question.text.casefold() in seen:
                continue
            tokens = _content_tokens(question.text)
            resolved = any(
                len(tokens & _content_tokens(candidate.text))
                >= self._config.resolution_overlap_tokens
                for candidate in candidates
                if candidate.index > unit.index
            )
            if resolved:
                continue
            seen.add(question.text.casefold())
            unresolved.append(
                UnresolvedIssue(
                    issue=question.text,
                    speaker=question.speaker,
                    source_segment_ids=list(question.source_segment_ids),
                )
            )
            if len(unresolved) >= self._config.max_unresolved_issues:
                break
        return unresolved

    def _follow_up_units(self, units: Sequence[_Unit]) -> list[_Unit]:
        candidates = [
            unit
            for unit in units
            if unit.intent in (None, IntentLabel.GENERAL_DISCUSSION)
            and not is_question(unit.text)
            and _is_suggestion(unit.text)
        ]
        chosen = _dedupe_similar(candidates, self._config.dedupe_similarity)
        return chosen[: self._config.max_follow_ups]

    def _discussion(
        self,
        units: Sequence[_Unit],
        *,
        exclude: set[int],
        chunk_of: dict[int, int],
        chunk_count: int,
    ) -> list[DiscussionPoint]:
        candidates = [
            unit
            for unit in units
            if unit.index not in exclude
            and unit.intent in (None, IntentLabel.GENERAL_DISCUSSION)
            and len(_content_tokens(unit.text)) >= self._config.min_discussion_tokens
        ]
        unique = _dedupe_similar(candidates, self._config.dedupe_similarity)
        chosen = _rank_with_chunk_quota(
            unique,
            limit=self._config.max_discussion_points,
            chunk_of=chunk_of,
            chunk_count=chunk_count,
        )
        return [
            DiscussionPoint(
                point=unit.text,
                speaker=unit.segment.speaker,
                sentiment=(
                    unit.segment.sentiment.value if unit.segment.sentiment else None
                ),
                source_segment_ids=[unit.segment_id],
            )
            for unit in chosen
        ]

    # -- summary -----------------------------------------------------------

    def _summary(
        self,
        units: Sequence[_Unit],
        *,
        chunks: Sequence[Sequence[_Unit]],
        decision_count: int,
        action_count: int,
        question_count: int,
    ) -> tuple[str, str, list[str], list[str]]:
        warnings: list[str] = []
        prefix = " ".join(
            part
            for part in (
                self._counts_sentence(
                    units,
                    decisions=decision_count,
                    action_items=action_count,
                    questions=question_count,
                ),
                self._sentiment_sentence(units),
            )
            if part
        )

        if self._config.abstractive and self._summarizer is not None:
            body, ids, notes = self._abstractive_summary(chunks)
            if body:
                return f"{prefix} {body}".strip(), "abstractive", ids, notes
            warnings.extend(notes)

        selected = self._summary_units(units)
        body = " ".join(_as_sentence(unit.text) for unit in selected)
        text = f"{prefix} {body}".strip()
        return text, "extractive", [unit.segment_id for unit in selected], warnings

    def _counts_sentence(
        self,
        units: Sequence[_Unit],
        *,
        decisions: int,
        action_items: int,
        questions: int,
    ) -> str:
        segments = f"{len(units)} transcript segment{'s' if len(units) != 1 else ''}"
        speakers = {unit.segment.speaker for unit in units if unit.segment.speaker}
        speaker_part = f" from {len(speakers)} speaker(s)" if speakers else ""
        return (
            f"The transcript contains {segments}{speaker_part}, with "
            f"{decisions} decision(s), {action_items} action item(s) and "
            f"{questions} question(s)/blocker(s)."
        )

    def _sentiment_sentence(self, units: Sequence[_Unit]) -> str | None:
        breakdown = self._sentiment_breakdown(units)
        if breakdown is None:
            return None
        return (
            f"Sentiment analysis covered {breakdown.analysed_segments} segment(s): "
            f"{breakdown.positive} positive, {breakdown.neutral} neutral and "
            f"{breakdown.negative} negative."
        )

    def _sentiment_breakdown(
        self, units: Sequence[_Unit]
    ) -> SentimentBreakdown | None:
        sentiments = [unit.segment.sentiment for unit in units if unit.segment.sentiment]
        if not sentiments:
            return None
        counts = Counter(sentiment.value for sentiment in sentiments)
        return SentimentBreakdown(
            positive=counts.get("positive", 0),
            neutral=counts.get("neutral", 0),
            negative=counts.get("negative", 0),
            analysed_segments=len(sentiments),
        )

    def _summary_units(self, units: Sequence[_Unit]) -> list[_Unit]:
        priority = {
            IntentLabel.KEY_DECISION: 3,
            IntentLabel.QUESTION_BLOCKER: 3,
            IntentLabel.ACTION_ITEM: 2,
            IntentLabel.GENERAL_DISCUSSION: 1,
            None: 1,
        }
        ranked = sorted(
            units,
            key=lambda unit: (-priority.get(unit.intent, 1), -len(unit.tokens), unit.index),
        )
        chosen: list[_Unit] = []
        for unit in ranked:
            if len(chosen) >= self._config.max_summary_sentences:
                break
            if any(
                _similarity(unit.tokens, other.tokens) >= self._config.dedupe_similarity
                for other in chosen
            ):
                continue
            chosen.append(unit)
        return sorted(chosen, key=lambda unit: unit.index)

    def _abstractive_summary(
        self,
        chunks: Sequence[Sequence[_Unit]],
    ) -> tuple[str | None, list[str], list[str]]:
        """Summarize each chunk, keeping only output grounded in that chunk."""
        assert self._summarizer is not None  # guarded by the caller
        max_chars = self._config.abstractive_max_chars
        # (summary, ids of the chunk it summarises)
        aggregated: list[tuple[str, list[str]]] = []
        warnings: list[str] = []

        for chunk in chunks:
            if not chunk:
                continue
            excerpt = "\n".join(
                f"{unit.segment.speaker or 'Unknown speaker'}: {unit.text}"
                for unit in chunk
            )
            prompt = (
                "Summarise this meeting excerpt in plain prose. Use only facts, "
                "names, numbers and commitments that appear in the excerpt; do not "
                "add owners, deadlines, decisions or opinions. "
                f"Return at most {max_chars} characters.\n\n{excerpt}"
            )
            try:
                raw = self._summarizer.summarize(prompt, max_chars=max_chars)
            except Exception as exc:  # the summarizer is an external boundary
                return None, [], [
                    f"abstractive summarisation failed ({exc}); the extractive summary is used"
                ]

            summary = _normalise(raw or "")
            if not summary:
                return None, [], [
                    "the abstractive summarizer returned an empty summary; "
                    "the extractive summary is used"
                ]
            if not _grounded(summary, excerpt):
                return None, [], [
                    "the abstractive summary added names, numbers or facts that are "
                    "not in the transcript; the extractive summary is used"
                ]
            if summary.casefold() in {part.casefold() for part, _ids in aggregated}:
                continue
            aggregated.append((summary, [unit.segment_id for unit in chunk]))

        # Controlled aggregation: whole chunk summaries only, within a bound.
        limit = max_chars * 2
        kept: list[str] = []
        kept_ids: list[str] = []
        dropped = 0
        for part, chunk_ids in aggregated:
            if len(" ".join([*kept, part])) > limit:
                dropped += 1
                continue
            kept.append(part)
            kept_ids.extend(chunk_ids)
        if dropped:
            warnings.append(
                f"{dropped} chunk summar{'ies were' if dropped != 1 else 'y was'} "
                "left out to keep the summary within the configured length"
            )
        text = " ".join(_as_sentence(part) for part in kept)
        if not text:  # pragma: no cover - the first part always fits the bound
            return None, [], ["the abstractive summary exceeded the configured length"]
        return text, kept_ids, warnings

    # -- overview and validation -------------------------------------------

    def _overview(
        self,
        mom_input: MomInput,
        units: Sequence[_Unit],
        *,
        decisions: int,
        action_items: int,
        questions: int,
        unresolved: int,
    ) -> MeetingOverview:
        speakers: list[str] = []
        for unit in units:
            speaker = (unit.segment.speaker or "").strip()
            if speaker and speaker not in speakers:
                speakers.append(speaker)

        starts = [
            unit.segment.start_time
            for unit in units
            if unit.segment.start_time is not None
        ]
        ends = [
            unit.segment.end_time for unit in units if unit.segment.end_time is not None
        ]
        duration = None
        if starts and ends:
            duration = round(max(ends) - min(starts), 3)

        return MeetingOverview(
            meeting_id=mom_input.meeting_id,
            title=mom_input.title,
            duration_seconds=duration,
            participant_count=len(speakers),
            participants=speakers,
            segment_count=len(units),
            decision_count=decisions,
            action_item_count=action_items,
            question_count=questions,
            unresolved_issue_count=unresolved,
            sentiment=self._sentiment_breakdown(units),
        )

    def _validate(self, mom: MinutesOfMeeting, units: Sequence[_Unit]) -> MinutesOfMeeting:
        """Enforce grounding, then re-validate the assembled document."""
        by_id = {unit.segment_id: unit for unit in units}
        known_ids = set(by_id)
        speakers = {unit.segment.speaker for unit in units if unit.segment.speaker}

        for item in mom.action_items:
            self._check_quote(
                item.task, item.source_segment_ids, by_id, known_ids, "action item"
            )
            if item.owner is not None and item.owner not in speakers:
                raise MomValidationError(
                    f"action item owner {item.owner!r} is not a speaker in the transcript"
                )
        for decision in mom.decisions:
            self._check_quote(
                decision.decision,
                decision.source_segment_ids,
                by_id,
                known_ids,
                "decision",
            )
        for point in mom.discussion_points:
            self._check_quote(
                point.point,
                point.source_segment_ids,
                by_id,
                known_ids,
                "discussion point",
            )
        for question in mom.questions:
            self._check_quote(
                question.text,
                question.source_segment_ids,
                by_id,
                known_ids,
                "question",
            )
        for issue in mom.unresolved_issues:
            self._check_quote(
                issue.issue,
                issue.source_segment_ids,
                by_id,
                known_ids,
                "unresolved issue",
            )
        for follow_up in mom.follow_up_recommendations:
            self._check_quote(
                follow_up.recommendation,
                follow_up.source_segment_ids,
                by_id,
                known_ids,
                "follow-up recommendation",
            )

        unknown = [
            segment_id
            for segment_id in mom.executive_summary.source_segment_ids
            if segment_id not in known_ids
        ]
        if unknown:
            raise MomValidationError(f"summary references unknown segments: {unknown[:3]}")

        return validate_minutes(mom.model_dump())

    def _check_quote(
        self,
        text: str,
        source_ids: Sequence[str],
        by_id: dict[str, _Unit],
        known_ids: set[str],
        label: str,
    ) -> None:
        if not source_ids:
            raise MomValidationError(f"{label} has no source segment ids")
        if len(set(source_ids)) != len(source_ids):
            raise MomValidationError(f"{label} repeats a source segment id")
        missing = [source_id for source_id in source_ids if source_id not in known_ids]
        if missing:
            raise MomValidationError(f"{label} references unknown segments: {missing[:3]}")
        if not any(by_id[source_id].text == text for source_id in source_ids):
            raise MomValidationError(f"{label} is not quoted verbatim from its source segment")
