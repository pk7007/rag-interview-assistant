"""Delete applications for good (P07, retention): `scripts/purge.py` is the command line.

One purge removes everything stored for a session: the database rows (session, turns, human
scores, review history, application form, CV record, idempotency receipt, shortlist marks), the
CV file in artifacts/cvs/ and the masked-answer vectors in the "answers" index.

Order: the database rows go first, in one transaction, because the database is what every
screen reads. Files and vectors are removed after that commit; if one of them fails, the
counts say so, and running the purge again with the same --session id removes what is left
(files and vectors are looked up by id even when the rows are already gone). Sessions with an
answer still being scored are skipped, so the background worker never writes to a deleted turn.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel
from sqlmodel import Session, col, delete, select

from app.cv import MEDIA_TYPES, cv_path
from app.errors import CvNotFoundError
from app.interview.models import (
    ApplicationReceipt,
    CandidateCV,
    CandidateProfile,
    HumanScore,
    InterviewSession,
    ReviewEvent,
    ShortlistEntry,
    Turn,
    TurnStatus,
)
from app.retrieval.store import VectorStore

# Children before parents (foreign keys point at interviewsession).
_CHILD_TABLES = (
    ReviewEvent,
    HumanScore,
    ShortlistEntry,
    ApplicationReceipt,
    CandidateCV,
    CandidateProfile,
    Turn,
)


class PurgeCounts(BaseModel):
    """What one purge removed (or would remove). Counts only: no ids, names or text."""

    sessions: int = 0
    skipped_scoring: int = 0
    rows: int = 0
    cv_files: int = 0
    answer_vectors: int = 0
    file_errors: int = 0


def sessions_older_than(db: Session, days: int, now: datetime | None = None) -> list[str]:
    """Ids of sessions created more than `days` days ago."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    return list(
        db.exec(select(InterviewSession.id).where(col(InterviewSession.created_at) < cutoff))
    )


def _being_scored(db: Session, session_ids: Sequence[str]) -> set[str]:
    return set(
        db.exec(
            select(Turn.session_id)
            .where(col(Turn.session_id).in_(session_ids))
            .where(col(Turn.status) == TurnStatus.SCORING.value)
        )
    )


def _cv_files(cv_dir: Path, session_ids: set[str]) -> list[Path]:
    files = []
    for sid in sorted(session_ids):
        for kind in MEDIA_TYPES:
            try:
                path = cv_path(cv_dir, sid, kind)  # refuses ids that are not session ids
            except CvNotFoundError:
                continue
            if path.exists():
                files.append(path)
    return files


def purge_sessions(
    db: Session,
    session_ids: Sequence[str],
    cv_dir: Path,
    answer_index: VectorStore | None,
    dry_run: bool = False,
) -> PurgeCounts:
    """Remove everything stored for these sessions. `dry_run` counts without deleting."""
    scoring = _being_scored(db, session_ids)
    targets = set(session_ids) - scoring
    ids = sorted(db.exec(select(InterviewSession.id).where(col(InterviewSession.id).in_(targets))))
    counts = PurgeCounts(sessions=len(ids), skipped_scoring=len(scoring))
    cv_files = _cv_files(cv_dir, targets)
    vector_ids = [
        doc_id
        for doc_id in (answer_index.ids() if answer_index else set())
        if doc_id.split(":", 1)[0] in targets  # answer vector ids are "<session>:<turn>:<hash>"
    ]
    if dry_run:
        for table in (*_CHILD_TABLES, InterviewSession):
            key = InterviewSession.id if table is InterviewSession else table.session_id
            counts.rows += len(db.exec(select(table).where(col(key).in_(ids))).all())
        counts.cv_files, counts.answer_vectors = len(cv_files), len(vector_ids)
        return counts

    if ids:
        for table in _CHILD_TABLES:
            counts.rows += db.exec(  # type: ignore[call-overload]
                delete(table).where(col(table.session_id).in_(ids))
            ).rowcount
        counts.rows += db.exec(  # type: ignore[call-overload]
            delete(InterviewSession).where(col(InterviewSession.id).in_(ids))
        ).rowcount
        db.commit()

    for path in cv_files:
        try:
            path.unlink()
            counts.cv_files += 1
        except OSError:
            counts.file_errors += 1
    if answer_index is not None and vector_ids:
        try:
            counts.answer_vectors = answer_index.delete(vector_ids)
        except Exception:
            counts.file_errors += 1
    return counts
