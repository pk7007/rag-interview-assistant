"""Score one masked answer and ground every item: the one path shared by the live interview
(app/interview/service.py) and the scoring evaluation (app/scoring/evaluation.py), so the
evaluation measures exactly what candidates go through.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.llm.client import LLMClient
from app.masking import MaskedText
from app.retrieval.retriever import RetrievedRubric
from app.scoring.grounding import GroundedItem, check_grounding
from app.scoring.scorer import ScoreReply, score_answer


class Graded(BaseModel):
    """One answer's grounded scores, and why (if at all) a human must review it."""

    model_config = ConfigDict(frozen=True)

    items: tuple[GroundedItem, ...]  # one per rubric item, in rubric order, then extras
    attempts: int
    reason: str | None  # why a human must review this answer; None when fully grounded
    scoring_failed: bool = False  # no valid reply after every attempt
    llm_unavailable: bool = False  # ...because the model could not be reached

    @property
    def fully_grounded(self) -> bool:
        return bool(self.items) and self.reason is None


def grade_answer(
    llm: LLMClient, question: str, rubric: RetrievedRubric, masked: MaskedText
) -> Graded:
    """Score the masked answer (validate, retry once), then ground every rubric item."""
    result = score_answer(llm, question, rubric, masked)
    if result.reply is None:
        # Every rubric item is then MISSING, so the panel still sees the full rubric to score.
        items = check_grounding(ScoreReply(items=[]), rubric, masked.text)
        reason = f"scoring failed after {result.attempts} attempts: {result.error}"
    else:
        items = check_grounding(result.reply, rubric, masked.text)
        flagged = [i.rubric_id for i in items if not i.accepted]
        reason = (
            f"{len(flagged)} rubric item(s) flagged by the grounding check" if flagged else None
        )
    return Graded(
        items=tuple(items),
        attempts=result.attempts,
        reason=reason,
        scoring_failed=result.reply is None,
        llm_unavailable=result.llm_unavailable,
    )
