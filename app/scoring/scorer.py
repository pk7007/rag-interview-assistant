"""Ask the LLM to score one masked answer against its rubric.

Every reply is validated with Pydantic. If the reply is not valid (bad JSON, wrong shape,
score out of range) or the LLM is unreachable, we retry once; after that the answer is
marked needs_human_review and the interview carries on. The flow never crashes here.
"""

from __future__ import annotations

import logging
import re

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from app.errors import LLMUnavailableError
from app.llm.client import LLMClient
from app.masking import MaskedText, fold_text
from app.prompts import load_prompt
from app.retrieval.retriever import RetrievedRubric

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 2  # first try + one retry

# Remove our delimiter tags from candidate text so an answer cannot "close" the data block and
# smuggle instructions outside it, or open a fake <reference_answer> block of its own.
# The closing ">" is optional, so a half tag ("</candidate_answer") is removed too.
_DELIMITER_RE = re.compile(r"</?\s*(?:candidate|reference)_answer\s*>?", re.IGNORECASE)

# Shown in place of the reference for a rubric snapshot stored before reference answers were
# kept (an answer asked before the upgrade whose question has since changed in the bank).
NO_REFERENCE = "(No reference answer is available for this question. Score from the rubric.)"


class RubricScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rubric_id: str
    # Strict: "5", 5.0 or true are invalid replies (retried once), not quietly accepted.
    score: StrictInt = Field(ge=0, le=5)
    evidence_quotes: list[str] = Field(default_factory=list, max_length=5)
    rationale: str = Field(default="", max_length=1000)


class ScoreReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[RubricScore] = Field(max_length=20)


class ScoringResult(BaseModel):
    reply: ScoreReply | None  # None when both attempts failed
    attempts: int
    needs_human_review: bool
    error: str | None = None
    llm_unavailable: bool = False  # the last attempt could not reach the model at all


def sanitize_answer(text: str) -> str:
    """Strip delimiter tags until none are left.

    One pass is not enough: removing the inner tag from `</candidate_</candidate_answer>answer>`
    leaves a working `</candidate_answer>`, so we repeat until the text stops changing.
    Look-alikes are folded first (fold_text: a fullwidth less-than sign becomes "<", and a
    zero-width space in the tag name is dropped). The masker already folded the answer, so
    this is a second guard; folding twice changes nothing.
    """
    text = fold_text(text)
    while True:
        cleaned = _DELIMITER_RE.sub("", text)
        if cleaned == text:
            return cleaned
        text = cleaned


def build_messages(question: str, rubric: RetrievedRubric, answer: MaskedText) -> tuple[str, str]:
    """System and user prompts. The answer goes inside <candidate_answer> delimiters.

    The rubric's reference answer (trusted text from our own bank) goes in its own
    <reference_answer> block, so the model can tell it apart from the candidate's words, the
    only place evidence quotes may come from. The grounding check enforces that: a quote
    copied from the reference is not in the answer and is flagged.
    """
    rubric_lines = "\n".join(f"- [{item.id}] {item.criterion}" for item in rubric.items)
    reference = (rubric.reference_answer or "").strip() or NO_REFERENCE
    user = load_prompt("score_user").substitute(
        question=question,
        reference=reference,
        rubric=rubric_lines,
        answer=sanitize_answer(answer.text),
    )
    return load_prompt("score_system").template, user


def score_answer(
    llm: LLMClient, question: str, rubric: RetrievedRubric, answer: MaskedText
) -> ScoringResult:
    """Score `answer`. Only accepts MaskedText, so unmasked text cannot reach the LLM."""
    if not isinstance(answer, MaskedText):  # belt and braces on top of the type hint
        raise TypeError("score_answer only accepts MaskedText")
    system, user = build_messages(question, rubric, answer)
    schema = ScoreReply.model_json_schema()
    error = None
    unavailable = False
    for attempt in range(1, MAX_ATTEMPTS + 1):
        unavailable = False
        try:
            raw = llm.complete_json(system, user, schema)
            reply = ScoreReply.model_validate_json(raw)
        except LLMUnavailableError as exc:
            error, unavailable = str(exc), True
        except ValidationError as exc:
            error = f"invalid reply: {exc.error_count()} validation error(s)"
        except Exception as exc:  # any other client failure: never crash the interview
            error = f"unexpected LLM client error ({type(exc).__name__})"
        else:
            return ScoringResult(reply=reply, attempts=attempt, needs_human_review=False)
        log.warning("scoring attempt %d for %s failed: %s", attempt, rubric.qid, error)
    return ScoringResult(
        reply=None,
        attempts=MAX_ATTEMPTS,
        needs_human_review=True,
        error=error,
        llm_unavailable=unavailable,
    )
