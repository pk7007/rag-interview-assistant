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
from app.interview.models import InterviewSession, Turn, TurnStatus
from app.scoring.grounding import GroundedItem, Status

NOTICE = (
    "AI-assisted first-round notes. Scores are suggestions grounded in quoted evidence. "
    "A question gets a score only if every rubric item passed the grounding check; "
    "otherwise it is marked for human review. A human panel makes every hiring decision."
)


class PanelScore(BaseModel):
    """One panelist's own 0-5 score for one rubric item."""

    model_config = ConfigDict(frozen=True)

    rubric_id: str
    panelist: str  # display name, so panelists can see who scored what
    score: int
    mine: bool  # True for the signed-in panelist's own score (the only one they can edit)


class QuestionReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    position: int
    qid: str
    question: str
    topic: str
    difficulty: int
    answered: bool
    # answered, and the AI is still scoring it in the background (no AI scores yet)
    scoring: bool = False
    masked_answer: str | None
    items: list[GroundedItem]
    accepted_items: int
    flagged_items: int
    question_score: float | None
    needs_human_review: bool
    review_reason: str | None
    # every panelist's own scores for this question's rubric items; empty until people enter them
    human_scores: list[PanelScore] = []
    retry_version: int | None = None


class ReportSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    questions_planned: int
    questions_answered: int
    questions_scoring: int = 0  # answered, AI scores not ready yet
    accepted_items: int
    flagged_items: int
    questions_needing_review: int
    mean_question_score: float | None  # mean over questions that have a score
    human_scored_items: int  # rubric items at least one panelist has scored


class CvSummary(BaseModel):
    """What the panel sees about the uploaded CV; the file is fetched from /sessions/{id}/cv."""

    model_config = ConfigDict(frozen=True)

    filename: str
    kind: str  # "pdf" or "docx"
    size: int  # bytes


class CandidateSummary(BaseModel):
    """The application form, for the panel only (never shown on candidate screens)."""

    model_config = ConfigDict(frozen=True)

    req_id: str
    job_title: str
    first_name: str
    last_name: str
    email: str
    phone: str
    experience: str
    message: str
    cv: CvSummary | None = None  # None for applications made before CV upload existed


class SessionReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    session_id: str
    role: str
    status: str
    created_at: datetime
    notice: str = NOTICE
    candidate: CandidateSummary | None = None  # None for sessions started before the portal
    summary: ReportSummary
    questions: list[QuestionReport]


def grounded_items(turn: Turn) -> list[GroundedItem]:
    if not turn.grounded_items_json:
        return []
    try:
        return [GroundedItem.model_validate(i) for i in json.loads(turn.grounded_items_json)]
    except (ValueError, TypeError, ValidationError) as exc:
        raise ReportDataError(f"stored scores for turn {turn.id} are unreadable") from exc


def _question_report(turn: Turn, human: list[PanelScore]) -> QuestionReport:
    items = grounded_items(turn)
    accepted = sum(i.accepted for i in items)
    scores = [h for h in human if h.rubric_id in {i.rubric_id for i in items}]
    # A failed job has no proposed grades to overwrite. Evidence disputes stay manual.
    retryable = (
        turn.status == TurnStatus.ANSWERED.value
        and turn.needs_human_review
        and turn.question_score is None
        and turn.masked_answer is not None
        and turn.rubric_json
        and not scores
        and items
        and all(i.status == Status.MISSING and i.score is None for i in items)
        and (turn.review_reason or "").startswith(
            ("scoring failed after", "scoring unavailable", "scoring error")
        )
    )
    return QuestionReport(
        position=turn.position,
        qid=turn.qid,
        question=turn.question,
        topic=turn.topic,
        difficulty=turn.difficulty,
        answered=turn.masked_answer is not None,
        scoring=turn.status == TurnStatus.SCORING.value,
        masked_answer=turn.masked_answer,
        items=items,
        accepted_items=accepted,
        flagged_items=len(items) - accepted,
        question_score=turn.question_score,
        needs_human_review=turn.needs_human_review,
        review_reason=turn.review_reason,
        human_scores=scores,
        retry_version=turn.scoring_attempt if retryable else None,
    )


def build_report(
    session: InterviewSession, turns: list[Turn], human_scores: list[PanelScore] | None = None
) -> SessionReport:
    human = human_scores or []
    questions = [_question_report(t, human) for t in sorted(turns, key=lambda t: t.position)]
    scores = [q.question_score for q in questions if q.question_score is not None]
    summary = ReportSummary(
        questions_planned=session.num_questions,
        questions_answered=sum(q.answered for q in questions),
        questions_scoring=sum(q.scoring for q in questions),
        accepted_items=sum(q.accepted_items for q in questions),
        flagged_items=sum(q.flagged_items for q in questions),
        questions_needing_review=sum(q.needs_human_review for q in questions),
        mean_question_score=round(mean(scores), 2) if scores else None,
        human_scored_items=len({h.rubric_id for q in questions for h in q.human_scores}),
    )
    return SessionReport(
        session_id=session.id,
        role=session.role,
        status=session.status,
        created_at=session.created_at,
        summary=summary,
        questions=questions,
    )
