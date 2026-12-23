"""Panel-side reads and writes: the session list, the report, and the panel's own scores.

These need only the database (no vector store, no masker, no LLM), so they stay fast and keep
working when the model side is down. The API guards every function here with the panel token.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict
from sqlalchemy import case, delete, func, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlmodel import Session, col, select

from app.cv import cv_path
from app.errors import (
    CvIntegrityError,
    CvNotFoundError,
    InvalidHumanScoreError,
    ReviewConflictError,
    SessionNotFoundError,
)
from app.interview.models import (
    CandidateCV,
    CandidateProfile,
    HumanScore,
    InterviewSession,
    Panelist,
    ReviewEvent,
    Turn,
    TurnStatus,
)
from app.report import (
    CandidateSummary,
    CvSummary,
    PanelScore,
    SessionReport,
    build_report,
    grounded_items,
)


class SessionSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    session_id: str
    candidate_name: str | None  # None for sessions started before the candidate portal
    job_title: str | None
    role: str
    status: str
    created_at: datetime
    num_questions: int
    questions_answered: int
    questions_scoring: int = 0  # answered, AI scores not ready yet
    questions_needing_review: int


def _full_name(profile: CandidateProfile | None) -> str | None:
    return f"{profile.first_name} {profile.last_name}" if profile else None


def _session(db: Session, session_id: str) -> InterviewSession:
    session = db.get(InterviewSession, session_id)
    if session is None:
        raise SessionNotFoundError(f"no session {session_id!r}")
    return session


def _turns(db: Session, session_id: str) -> list[Turn]:
    statement = select(Turn).where(Turn.session_id == session_id).order_by(col(Turn.position))
    return list(db.exec(statement))


def _panel_scores(db: Session, session_id: str, viewer_id: int | None) -> list[PanelScore]:
    """Every panelist's scores for this session, marking the viewer's own as `mine`."""
    rows = db.exec(
        select(HumanScore, Panelist)
        .join(Panelist, col(HumanScore.panelist_id) == col(Panelist.id))
        .where(HumanScore.session_id == session_id)
        .order_by(col(Panelist.display_name), col(Panelist.id), col(HumanScore.rubric_id))
    )
    return [
        PanelScore(
            rubric_id=score.rubric_id,
            panelist=panelist.display_name,
            score=score.score,
            mine=score.panelist_id == viewer_id,
        )
        for score, panelist in rows
    ]


def _own_scores(db: Session, session_id: str, panelist_id: int) -> dict[str, int]:
    rows = db.exec(
        select(HumanScore).where(
            HumanScore.session_id == session_id, HumanScore.panelist_id == panelist_id
        )
    )
    return {row.rubric_id: row.score for row in rows}


def session_report(db: Session, session_id: str, viewer_id: int | None = None) -> SessionReport:
    """The panel report, with every panelist's scores (the viewer's own marked `mine`;
    with no viewer, none is)."""
    session = _session(db, session_id)
    report = build_report(session, _turns(db, session_id), _panel_scores(db, session_id, viewer_id))
    profile = db.get(CandidateProfile, session_id)
    if profile is None:
        return report
    record = db.get(CandidateCV, session_id)
    cv = None if record is None else CvSummary.model_validate(record, from_attributes=True)
    candidate = CandidateSummary.model_validate(profile, from_attributes=True)
    return report.model_copy(update={"candidate": candidate.model_copy(update={"cv": cv})})


def stored_cv(db: Session, cv_dir: Path, session_id: str) -> tuple[CandidateCV, bytes]:
    """Return the verified bytes so the HTTP response never reopens the file."""
    record = db.get(CandidateCV, session_id)
    if record is None:
        raise CvNotFoundError("no CV for this session")
    path = cv_path(cv_dir, session_id, record.kind)
    if not path.is_file():
        raise CvNotFoundError("no CV for this session")
    # Serve only the exact file that was uploaded: a replaced or corrupted file is refused.
    try:
        with path.open("rb") as source:
            data = source.read(record.size + 1)
    except FileNotFoundError as exc:
        raise CvNotFoundError("no CV for this session") from exc
    if len(data) != record.size or hashlib.sha256(data).hexdigest() != record.sha256:
        raise CvIntegrityError("the stored CV does not match the uploaded file")
    return record, data


def _answered_counts(db: Session, session_ids: list[str]) -> dict[str, tuple[int, int, int]]:
    """{session_id: (answered, still scoring, needing review)} for the given sessions, in one
    grouped query. An answer still being scored counts as answered."""
    done = (TurnStatus.ANSWERED.value, TurnStatus.SCORING.value)
    statement = (
        select(
            Turn.session_id,
            func.count(),
            func.sum(case((col(Turn.status) == TurnStatus.SCORING.value, 1), else_=0)),
            func.sum(case((col(Turn.needs_human_review), 1), else_=0)),
        )
        .where(col(Turn.status).in_(done), col(Turn.session_id).in_(session_ids))
        .group_by(col(Turn.session_id))
    )
    return {
        sid: (answered, scoring or 0, review or 0)
        for sid, answered, scoring, review in db.exec(statement)
    }


def list_sessions(
    db: Session, limit: int = 50, offset: int = 0, req_ids: set[str] | None = None
) -> list[SessionSummary]:
    """Sessions, newest first, with enough counts to pick one to review. `req_ids` keeps only
    applications for those positions (the panel passes the signed-in panelist's assignments)."""
    statement = select(InterviewSession)
    if req_ids is not None:
        statement = statement.join(
            CandidateProfile, col(CandidateProfile.session_id) == col(InterviewSession.id)
        ).where(col(CandidateProfile.req_id).in_(req_ids))
    sessions = list(
        db.exec(
            statement.order_by(col(InterviewSession.created_at).desc()).offset(offset).limit(limit)
        )
    )
    counts = _answered_counts(db, [s.id for s in sessions])
    profiles = {
        p.session_id: p
        for p in db.exec(
            select(CandidateProfile).where(
                col(CandidateProfile.session_id).in_([s.id for s in sessions])
            )
        )
    }
    return [
        SessionSummary(
            session_id=s.id,
            candidate_name=_full_name(profiles.get(s.id)),
            job_title=profiles[s.id].job_title if s.id in profiles else None,
            role=s.role,
            status=s.status,
            created_at=s.created_at,
            num_questions=s.num_questions,
            questions_answered=counts.get(s.id, (0, 0, 0))[0],
            questions_scoring=counts.get(s.id, (0, 0, 0))[1],
            questions_needing_review=counts.get(s.id, (0, 0, 0))[2],
        )
        for s in sessions
    ]


def _lock_review(db: Session, session_id: str) -> None:
    # SQLite acquires its writer lock on DML. Serialize the eligibility check and
    # write across requests, including a reviewer saving while a colleague retries.
    db.execute(
        update(InterviewSession)
        .where(col(InterviewSession.id) == session_id)
        .values(status=InterviewSession.status)
        .execution_options(synchronize_session=False)
    )
    db.expire_all()
    _session(db, session_id)


def claim_retry(
    db: Session, session_id: str, position: int, panelist_id: int, version: int
) -> tuple[int, int]:
    """Claim a specific failed attempt once, retaining the old criteria until completion.
    Returns (turn id, the new attempt number) as stored, for the scoring job."""
    _lock_review(db, session_id)
    report = session_report(db, session_id, panelist_id)
    eligible = any(q.position == position and q.retry_version == version for q in report.questions)
    if not eligible:
        db.rollback()
        raise ReviewConflictError("Retry unavailable. Reload the report to see the latest scores.")
    turn = next(t for t in _turns(db, session_id) if t.position == position)
    if turn.id is None:  # stored rows always have an id; explicit instead of `assert`
        db.rollback()
        raise ReviewConflictError("Retry unavailable. Reload the report.")
    turn_id = turn.id
    turn.status = TurnStatus.SCORING.value
    turn.scoring_attempt += 1
    db.add(
        ReviewEvent(
            session_id=session_id,
            panelist_id=panelist_id,
            position=position,
            retry_attempt=turn.scoring_attempt,
        )
    )
    attempt = turn.scoring_attempt
    db.commit()
    return turn_id, attempt


def save_human_scores(
    db: Session, session_id: str, panelist_id: int, scores: Sequence[tuple[str, int | None]]
) -> dict[str, int]:
    """Store one panelist's own scores. A score of None clears that item. Returns that
    panelist's stored scores. Other panelists' scores are never touched.

    Only rubric items of questions this session has answered can be scored, so a typo in a
    rubric id is an error, not a silently orphaned row. The 0-5 range is checked by the API
    model before this runs.
    """
    ids = [rid for rid, _ in scores]
    duplicates = sorted({rid for rid in ids if ids.count(rid) > 1})
    if duplicates:
        raise InvalidHumanScoreError(f"rubric id given more than once: {duplicates}")
    _lock_review(db, session_id)
    allowed = {
        item.rubric_id: turn.position
        for turn in _turns(db, session_id)
        if turn.status == TurnStatus.ANSWERED.value
        for item in grounded_items(turn)
        if item.criterion is not None  # ids the model invented are not real rubric items
    }
    unknown = sorted(set(ids) - allowed.keys())
    if unknown:
        db.rollback()
        raise InvalidHumanScoreError(f"not a rubric item of an answered question: {unknown}")

    current = _own_scores(db, session_id, panelist_id)
    now = datetime.now(UTC)
    for rubric_id, score in scores:
        if current.get(rubric_id) == score:
            continue
        db.add(
            ReviewEvent(
                session_id=session_id,
                panelist_id=panelist_id,
                position=allowed[rubric_id],
                rubric_id=rubric_id,
                previous=current.get(rubric_id),
                score=score,
            )
        )
        if score is None:
            db.exec(
                delete(HumanScore).where(
                    col(HumanScore.session_id) == session_id,
                    col(HumanScore.rubric_id) == rubric_id,
                    col(HumanScore.panelist_id) == panelist_id,
                )
            )
            continue
        # One atomic INSERT ... ON CONFLICT DO UPDATE: two panelists saving the same item at
        # once both succeed (last write wins) instead of one hitting the unique constraint.
        insert = sqlite_insert(HumanScore).values(
            session_id=session_id,
            rubric_id=rubric_id,
            panelist_id=panelist_id,
            score=score,
            updated_at=now,
        )
        db.exec(
            insert.on_conflict_do_update(
                index_elements=["session_id", "rubric_id", "panelist_id"],
                set_={"score": insert.excluded.score, "updated_at": insert.excluded.updated_at},
            )
        )
    db.commit()
    return _own_scores(db, session_id, panelist_id)
