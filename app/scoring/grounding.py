"""Grounding check (CLAUDE.md hard rule). Pure functions, no LLM, easy to test.

A rubric score is ACCEPTED only if:
  1. its rubric_id is one of the ids retrieved for this question, and
  2. every evidence quote appears in the masked answer (whitespace- and case-normalised), and
  3. a score above 0 has at least one quote (no evidence, no credit).
Anything else is flagged with a reason and does not count towards the totals.
"""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, computed_field

from app.masking import fold_text
from app.retrieval.retriever import RetrievedRubric
from app.scoring.scorer import ScoreReply

# A quote must be at least 3 words: "the" or "a hash" would match almost any answer.
MIN_QUOTE_WORDS = 3


class Status(StrEnum):
    ACCEPTED = "accepted"
    UNKNOWN_RUBRIC_ID = "unknown_rubric_id"  # id was not retrieved for this question
    QUOTE_NOT_FOUND = "quote_not_found"  # a quote is not in the answer (or too short)
    NO_EVIDENCE = "no_evidence"  # score > 0 without any quote
    DUPLICATE = "duplicate"  # the model scored the same rubric item twice
    MISSING = "missing"  # the model did not score this rubric item


class GroundedItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    rubric_id: str
    criterion: str | None  # None for ids that are not in the rubric
    score: int | None
    evidence_quotes: tuple[str, ...] = ()
    rationale: str = ""
    status: Status

    @computed_field  # type: ignore[prop-decorator]
    @property
    def accepted(self) -> bool:
        return self.status is Status.ACCEPTED


# Curly quotes and long dashes count as their plain versions: a model often "straightens"
# them when it copies a quote.
_PLAIN = str.maketrans(
    {
        chr(0x2018): "'",  # left single quote
        chr(0x2019): "'",  # right single quote (also the curly apostrophe)
        chr(0x201C): '"',  # left double quote
        chr(0x201D): '"',  # right double quote
        chr(0x2013): "-",  # en dash
        chr(0x2014): "-",  # em dash
    }
)


def normalise(text: str) -> str:
    """Compare text loosely: Unicode compatibility form (NFKC), no invisible format
    characters, plain quotes and dashes, all whitespace collapsed, case ignored."""
    text = fold_text(text).translate(_PLAIN)
    return " ".join(text.split()).casefold()


def quote_in_answer(quote: str, normalised_answer: str) -> bool:
    """The quote must appear as whole words: "safe for production" is NOT found in "unsafe
    for production", which would reverse the meaning. Punctuation inside the quote must match
    exactly (it can carry meaning in code)."""
    q = normalise(quote)
    if len(q.split()) < MIN_QUOTE_WORDS:
        return False
    pattern = rf"(?<![0-9a-z_]){re.escape(q)}(?![0-9a-z_])"
    return re.search(pattern, normalised_answer) is not None


def check_grounding(
    reply: ScoreReply, rubric: RetrievedRubric, masked_answer: str
) -> list[GroundedItem]:
    """One GroundedItem per rubric item (in rubric order), then any extra ids flagged."""
    answer = normalise(masked_answer)
    criteria = {item.id: item.criterion for item in rubric.items}
    by_id: dict[str, GroundedItem] = {}
    extras: list[GroundedItem] = []

    for scored in reply.items:
        if scored.rubric_id not in rubric.ids:
            status = Status.UNKNOWN_RUBRIC_ID
        elif scored.rubric_id in by_id:
            status = Status.DUPLICATE
        elif not all(quote_in_answer(q, answer) for q in scored.evidence_quotes):
            status = Status.QUOTE_NOT_FOUND
        # (all() of an empty list is True, so a quote-less item reaches this check.)
        elif scored.score > 0 and not scored.evidence_quotes:
            status = Status.NO_EVIDENCE
        else:
            status = Status.ACCEPTED
        item = GroundedItem(
            rubric_id=scored.rubric_id,
            criterion=criteria.get(scored.rubric_id),
            score=scored.score,
            evidence_quotes=tuple(scored.evidence_quotes),
            rationale=scored.rationale,
            status=status,
        )
        if status in (Status.UNKNOWN_RUBRIC_ID, Status.DUPLICATE):
            extras.append(item)
        else:
            by_id[scored.rubric_id] = item

    ordered = [
        by_id.get(
            r.id,
            GroundedItem(rubric_id=r.id, criterion=r.criterion, score=None, status=Status.MISSING),
        )
        for r in rubric.items
    ]
    return ordered + extras
