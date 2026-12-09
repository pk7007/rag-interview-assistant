"""Panel-side reads and writes: the session list, the report, and the panel's own scores.

These need only the database (no vector store, no masker, no LLM), so they stay fast and keep
working when the model side is down. The API guards every function here with the panel token.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict
from sqlmodel import Session, col, select

from app.errors import InvalidHumanScoreError, SessionNotFoundError
from app.interview.models import HumanScore, InterviewSession, Turn, TurnStatus
from app.report import SessionReport, build_report, grounded_items


class SessionSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    session_id: str
    role: str
    status: str
    created_at: datetime
    num_questions: int
    questions_answered: int
    questions_needing_review: int


def _session(db: Session, session_id: str) -> InterviewSession:
    session = db.get(InterviewSession, session_id)
    if session is None:
        raise SessionNotFoundError(f"no session {session_id!r}")
    return session


def _turns(db: Session, session_id: str) -> list[Turn]:
    statement = select(Turn).where(Turn.session_id == session_id).order_by(col(Turn.position))
    return list(db.exec(statement))


def _human_scores(db: Session, session_id: str) -> dict[str, int]:
    rows = db.exec(select(HumanScore).where(HumanScore.session_id == session_id))
    return {row.rubric_id: row.score for row in rows}


def session_report(db: Session, session_id: str) -> SessionReport:
    """The panel report, including any scores the panel has already entered."""
    session = _session(db, session_id)
    return build_report(session, _turns(db, session_id), _human_scores(db, session_id))


def list_sessions(db: Session) -> list[SessionSummary]:
    """Every session, newest first, with enough counts to pick one to review."""
    sessions = db.exec(select(InterviewSession).order_by(col(InterviewSession.created_at).desc()))
    summaries = []
    for s in sessions:
        turns = _turns(db, s.id)
        answered = [t for t in turns if t.status == TurnStatus.ANSWERED.value]
        summaries.append(
            SessionSummary(
                session_id=s.id,
                role=s.role,
                status=s.status,
                created_at=s.created_at,
                num_questions=s.num_questions,
                questions_answered=len(answered),
                questions_needing_review=sum(t.needs_human_review for t in answered),
            )
        )
    return summaries


def save_human_scores(
    db: Session, session_id: str, scores: Sequence[tuple[str, int | None]]
) -> dict[str, int]:
    """Store the panel's scores. A score of None clears that item. Returns all stored scores.

    Only rubric items of questions this session has answered can be scored, so a typo in a
    rubric id is an error, not a silently orphaned row.
    """
    _session(db, session_id)
    allowed = {
        item.rubric_id
        for turn in _turns(db, session_id)
        if turn.status == TurnStatus.ANSWERED.value
        for item in grounded_items(turn)
        if item.criterion is not None  # ids the model invented are not real rubric items
    }
    unknown = sorted({rid for rid, _ in scores} - allowed)
    if unknown:
        raise InvalidHumanScoreError(f"not a rubric item of an answered question: {unknown}")

    existing = {
        row.rubric_id: row
        for row in db.exec(select(HumanScore).where(HumanScore.session_id == session_id))
    }
    for rubric_id, score in scores:
        row = existing.get(rubric_id)
        if score is None:
            if row is not None:
                db.delete(row)
            continue
        if not 0 <= score <= 5:
            raise InvalidHumanScoreError(f"score for {rubric_id} must be 0-5")
        if row is None:
            row = HumanScore(session_id=session_id, rubric_id=rubric_id, score=score)
            existing[rubric_id] = row
        row.score = score
        row.updated_at = datetime.now(UTC)
        db.add(row)
    db.commit()
    return _human_scores(db, session_id)
