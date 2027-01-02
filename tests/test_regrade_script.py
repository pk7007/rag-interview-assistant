"""The regrade script hands out statuses per occurrence, so a duplicate id is not merged."""

from __future__ import annotations

from app.retrieval.retriever import RetrievedRubric, RetrievedRubricItem
from app.scoring.grounding import Status, check_grounding
from app.scoring.scorer import RubricScore, ScoreReply
from scripts.regrade_scoring_run import item_statuses

RUBRIC = RetrievedRubric(
    qid="q",
    items=(
        RetrievedRubricItem(id="q-r1", qid="q", position=1, criterion="one"),
        RetrievedRubricItem(id="q-r2", qid="q", position=2, criterion="two"),
    ),
)
ANSWER = "an inner join keeps only matching rows"


def _stored(rubric_id: str, score: int | None, quote: str = "") -> dict[str, object]:
    return {"rubric_id": rubric_id, "ai_score": score, "evidence_quotes": [quote] if quote else []}


def test_duplicate_id_keeps_the_first_status_and_flags_only_the_later_copy() -> None:
    items = [
        _stored("q-r1", 4, "keeps only matching rows"),
        _stored("q-r1", 2, "keeps only matching rows"),
        _stored("q-r2", None),
    ]
    reply = ScoreReply(
        items=[
            RubricScore.model_validate(
                {
                    "rubric_id": i["rubric_id"],
                    "score": i["ai_score"],
                    "evidence_quotes": i["evidence_quotes"],
                }
            )
            for i in items
            if i["ai_score"] is not None
        ]
    )
    grounded = check_grounding(reply, RUBRIC, ANSWER)
    assert item_statuses(grounded, items) == [
        Status.ACCEPTED.value,
        Status.DUPLICATE.value,
        Status.MISSING.value,
    ]
