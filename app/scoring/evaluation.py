"""Scoring evaluation, part 1: run a fixed set of dummy answers through the live grading path.

Each answer goes through the same steps as a real interview answer: Masker.mask, get_rubric,
then grade_answer (score + grounding). Nothing here reimplements scoring; it only records what
happened, so `results/scoring_run.json` describes the real system.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from statistics import median
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from app.errors import EvalDataError
from app.kb.schema import Question, QuestionBank
from app.llm.client import LLMClient
from app.masking import Masker
from app.retrieval.retriever import get_rubric
from app.retrieval.store import VectorStore
from app.scoring.grading import grade_answer
from app.scoring.grounding import Status

Quality = Literal["strong", "partial", "weak", "off_topic"]
MAX_ANSWER_CHARS = 5000  # same limit as the interview API


class AnswerCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Annotated[str, StringConstraints(pattern=r"^ans-\d{3}$")]
    qid: str
    intended_quality: Quality  # the writer's intent; never shown to human scorers
    answer: Annotated[str, StringConstraints(min_length=1, max_length=MAX_ANSWER_CHARS)]


class AnswerSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    note: str = ""
    answers: list[AnswerCase] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> AnswerSet:
        seen: set[str] = set()
        for a in self.answers:
            if a.id in seen:
                raise ValueError(f"duplicate answer id {a.id!r}")
            seen.add(a.id)
        return self


def load_answer_set(path: Path, bank: QuestionBank) -> AnswerSet:
    """Load and validate the answer set; every qid must be a question in the bank."""
    try:
        answer_set = AnswerSet.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise EvalDataError(f"answer set not found: {path.name}") from exc
    except ValidationError as exc:
        raise EvalDataError(f"{path.name} is invalid: {exc.error_count()} error(s)\n{exc}") from exc
    known = {q.id for q in bank.questions}
    unknown = sorted({a.qid for a in answer_set.answers} - known)
    if unknown:
        raise EvalDataError(f"{path.name} names questions not in the bank: {unknown}")
    return answer_set


def fingerprint(data: Any) -> str:
    """Short hash of JSON-able content (not file formatting), like bank_fingerprint."""
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def text_fingerprint(text: str) -> str:
    """Fingerprint of a text that ignores whitespace differences (spaces, CRLF vs LF), so a
    sheet that went through Excel still matches the run when its words did not change."""
    return fingerprint(" ".join(text.split()))


# ---- one answer -------------------------------------------------------------------------------


class ItemResult(BaseModel):
    """One rubric item as the system scored it. Only ACCEPTED scores count in the report."""

    model_config = ConfigDict(frozen=True)

    rubric_id: str
    ai_score: int | None
    ai_status: Status
    evidence_quotes: tuple[str, ...] = ()


class CaseResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    answer_id: str
    qid: str
    role: str
    intended_quality: Quality
    answer_sha: str  # text_fingerprint of the masked answer, to spot a stale human score
    attempts: int
    needs_human_review: bool
    reason: str | None
    scoring_failed: bool  # no valid model reply after every attempt
    llm_unavailable: bool  # ...because the model could not be reached
    seconds: float  # wall time of the scoring call(s) only, retries included
    items: tuple[ItemResult, ...]


def run_case(
    case: AnswerCase,
    question: Question,
    store: VectorStore,
    masker: Masker,
    llm: LLMClient,
    clock: Callable[[], float] = time.perf_counter,
) -> tuple[CaseResult, str]:
    """Grade one answer the way the interview does. Returns the result and the masked text."""
    if question.id != case.qid:
        raise EvalDataError(f"{case.id} is for {case.qid}, not {question.id}")
    masked = masker.mask(case.answer)  # MaskingError propagates: fail closed, as in interviews
    rubric = get_rubric(store, case.qid)
    start = clock()
    graded = grade_answer(llm, question.question, rubric, masked)
    seconds = clock() - start
    items = tuple(
        ItemResult(
            rubric_id=i.rubric_id,
            ai_score=i.score,
            ai_status=i.status,
            evidence_quotes=i.evidence_quotes,
        )
        for i in graded.items
    )
    result = CaseResult(
        answer_id=case.id,
        qid=case.qid,
        role=question.role.value,
        intended_quality=case.intended_quality,
        answer_sha=text_fingerprint(masked.text),
        attempts=graded.attempts,
        needs_human_review=graded.reason is not None,
        reason=graded.reason,
        scoring_failed=graded.scoring_failed,
        llm_unavailable=graded.llm_unavailable,
        seconds=round(seconds, 2),
        items=items,
    )
    return result, masked.text


# ---- the whole run ----------------------------------------------------------------------------

_EXTRA = {Status.UNKNOWN_RUBRIC_ID, Status.DUPLICATE}  # not one of the question's rubric items


def nearest_rank(values: list[float], pct: float) -> float:
    """The pct-th percentile by the nearest-rank method (always an observed value)."""
    if not values:
        raise ValueError("no values")
    ordered = sorted(values)
    rank = max(1, math.ceil(len(ordered) * pct / 100))
    return ordered[rank - 1]


def grounding_breakdown(results: list[CaseResult]) -> dict[str, int]:
    """What "accepted" is made of, so it is not read as "every score was checked against a quote".

    A score of 0 needs no quote (there is nothing in the answer to quote), so it passes the
    grounding check without any quote being checked. Those are counted on their own.
    """
    items = [i for r in results for i in r.items if i.ai_status not in _EXTRA]
    accepted = [i for i in items if i.ai_status is Status.ACCEPTED]
    return {
        "rubric_items": len(items),
        "accepted_with_quotes_checked": sum(1 for i in accepted if i.evidence_quotes),
        "accepted_score_0_no_quote_needed": sum(1 for i in accepted if not i.evidence_quotes),
        "flagged": len(items) - len(accepted),
    }


def summarise(results: list[CaseResult]) -> dict[str, Any]:
    """Counts and timings measured in this run. Nothing here is estimated.

    Timings cover the scoring call only (not masking or retrieval), over answers that were
    actually scored, so a model that was down does not make scoring look fast. The first
    answer also includes loading the model into memory.
    """
    rubric_items = [i for r in results for i in r.items if i.ai_status not in _EXTRA]
    statuses = Counter(i.ai_status.value for r in results for i in r.items)
    accepted = sum(1 for i in rubric_items if i.ai_status is Status.ACCEPTED)
    seconds = [r.seconds for r in results if not r.scoring_failed]
    return {
        "answers": len(results),
        "rubric_items": len(rubric_items),
        "accepted_items": accepted,
        "accepted_rate": round(accepted / len(rubric_items), 3) if rubric_items else None,
        "status_counts": dict(sorted(statuses.items())),
        "answers_needing_review": sum(r.needs_human_review for r in results),
        "answers_scoring_failed": sum(r.scoring_failed for r in results),
        "answers_llm_unavailable": sum(r.llm_unavailable for r in results),
        "scoring_seconds_per_scored_answer": {
            "n": len(seconds),
            "median": round(median(seconds), 2),
            "p90": round(nearest_rank(seconds, 90), 2),
            "max": round(max(seconds), 2),
            "total": round(sum(seconds), 1),
        }
        if seconds
        else None,
    }
