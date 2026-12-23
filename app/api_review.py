"""Panel review routes: the review history of a session and retrying a failed AI score.

Split out of app/api_panel.py to keep modules small. Same rules: sign-in required, responses
never cached, module exceptions are turned into HTTP errors only by app/api.py.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy.engine import Engine
from sqlmodel import col, select

from app.api_panel import DbDep, PanelistDep, _id, _no_store
from app.deps import get_llm, get_scoring_worker, get_store
from app.errors import ScoringUnavailableError, SessionNotFoundError
from app.interview.models import InterviewSession, Panelist, ReviewEvent
from app.interview.panel import claim_retry
from app.interview.scoring_worker import ScoringWorker, mark_for_human

HISTORY_LIMIT = 50

router = APIRouter(tags=["panel"], dependencies=[Depends(_no_store)])
WorkerDep = Annotated[ScoringWorker, Depends(get_scoring_worker)]


class RetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: StrictInt = Field(ge=0)


class ReviewChange(BaseModel):
    """One recorded edit, clear or retry. Never holds answer text or candidate details."""

    id: int
    panelist: str
    position: int
    rubric_id: str | None
    previous: int | None
    score: int | None
    retry_attempt: int | None
    created_at: datetime


@router.get(
    "/sessions/{session_id}/review-history",
    responses={404: {"description": "No such interview session"}},
)
def history(session_id: str, db: DbDep, panelist: PanelistDep) -> list[ReviewChange]:
    """The latest review events for one session, newest first."""
    if db.get(InterviewSession, session_id) is None:
        raise SessionNotFoundError(f"no session {session_id!r}")
    rows = db.exec(
        select(ReviewEvent, Panelist.display_name)
        .join(Panelist, col(Panelist.id) == col(ReviewEvent.panelist_id))
        .where(ReviewEvent.session_id == session_id)
        .order_by(col(ReviewEvent.id).desc())
        .limit(HISTORY_LIMIT)
    )
    return [
        ReviewChange(
            id=event.id,
            panelist=name,
            position=event.position,
            rubric_id=event.rubric_id,
            previous=event.previous,
            score=event.score,
            retry_attempt=event.retry_attempt,
            created_at=event.created_at.replace(tzinfo=UTC),
        )
        for event, name in rows
        if event.id is not None
    ]


@router.post(
    "/sessions/{session_id}/turns/{position}/retry",
    status_code=202,
    responses={
        409: {"description": "Not eligible, or the report changed: reload it"},
        503: {"description": "The scoring queue is unavailable: score by hand"},
    },
)
def retry_failed_score(
    session_id: str,
    position: int,
    body: RetryRequest,
    db: DbDep,
    panelist: PanelistDep,
    worker: WorkerDep,
) -> dict[str, int]:
    """Queue one more AI attempt for a fully failed answer, with its stored rubric."""
    # The attempt number comes from the database, not from the request body.
    turn_id, attempt = claim_retry(db, session_id, position, _id(panelist), body.version)
    try:
        worker.enqueue(cast(Engine, db.get_bind()), get_store, get_llm, turn_id, attempt=attempt)
    except Exception as exc:  # e.g. the worker was shut down: give the answer back to a person
        mark_for_human(db, turn_id, "scoring unavailable; score by hand", attempt)
        raise ScoringUnavailableError("Retry could not start. Score this answer by hand.") from exc
    return {"attempt": attempt}
