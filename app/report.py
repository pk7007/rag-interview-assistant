"""Build the panel report for one session. Read-only: it never changes stored data.

`human_scores` come only from the panel (entered by people in the Report screen). The app
never computes or fills them (CLAUDE.md hard rule).
"""

from __future__ import annotations

import json
from datetime import datetime
from statistics import mean

from pydantic import BaseModel, ConfigDict, ValidationError

from app.errors import ReportDataError
from app.interview.models import InterviewSession, Turn
from app.scoring.grounding import GroundedItem

NOTICE = (
    "AI-assisted first-round notes. Scores are suggestions grounded in quoted evidence. "
    "A question gets a score only if every rubric item passed the grounding check; "
    "otherwise it is marked for human review. A human panel makes every hiring decision."
)


class QuestionReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    position: int
    qid: str
    question: str
    topic: str
    difficulty: int
    answered: bool
    masked_answer: str | None
    items: list[GroundedItem]
    accepted_items: int
    flagged_items: int
    question_score: float | None
    needs_human_review: bool
    review_reason: str | None
    # rubric_id -> the panel's own 0-5 score; empty until a person enters one
    human_scores: dict[str, int] = {}


class ReportSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    questions_planned: int
    questions_answered: int
    accepted_items: int
    flagged_items: int
    questions_needing_review: int
    mean_question_score: float | None  # mean over questions that have a score
    human_scored_items: int  # rubric items the panel has scored so far


class SessionReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    session_id: str
    role: str
    status: str
    created_at: datetime
    notice: str = NOTICE
    summary: ReportSummary
    questions: list[QuestionReport]


def grounded_items(turn: Turn) -> list[GroundedItem]:
    if not turn.grounded_items_json:
        return []
    try:
        return [GroundedItem.model_validate(i) for i in json.loads(turn.grounded_items_json)]
    except (ValueError, TypeError, ValidationError) as exc:
        raise ReportDataError(f"stored scores for turn {turn.id} are unreadable") from exc


def _question_report(turn: Turn, human: dict[str, int]) -> QuestionReport:
    items = grounded_items(turn)
    accepted = sum(i.accepted for i in items)
    return QuestionReport(
        position=turn.position,
        qid=turn.qid,
        question=turn.question,
        topic=turn.topic,
        difficulty=turn.difficulty,
        answered=turn.masked_answer is not None,
        masked_answer=turn.masked_answer,
        items=items,
        accepted_items=accepted,
        flagged_items=len(items) - accepted,
        question_score=turn.question_score,
        needs_human_review=turn.needs_human_review,
        review_reason=turn.review_reason,
        human_scores={i.rubric_id: human[i.rubric_id] for i in items if i.rubric_id in human},
    )


def build_report(
    session: InterviewSession, turns: list[Turn], human_scores: dict[str, int] | None = None
) -> SessionReport:
    human = human_scores or {}
    questions = [_question_report(t, human) for t in sorted(turns, key=lambda t: t.position)]
    scores = [q.question_score for q in questions if q.question_score is not None]
    summary = ReportSummary(
        questions_planned=session.num_questions,
        questions_answered=sum(q.answered for q in questions),
        accepted_items=sum(q.accepted_items for q in questions),
        flagged_items=sum(q.flagged_items for q in questions),
        questions_needing_review=sum(q.needs_human_review for q in questions),
        mean_question_score=round(mean(scores), 2) if scores else None,
        human_scored_items=sum(len(q.human_scores) for q in questions),
    )
    return SessionReport(
        session_id=session.id,
        role=session.role,
        status=session.status,
        created_at=session.created_at,
        summary=summary,
        questions=questions,
    )
