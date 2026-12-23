"""Delete applications for good (P07, retention): `scripts/purge.py` is the command line.

One purge removes everything stored for a session: the database rows (session, turns, human
scores, review history, application form, CV record, idempotency receipt, shortlist marks), the
CV file in artifacts/cvs/ and the masked-answer vectors in the "answers" index.

Order: the database rows go first, in one transaction, because the database is what every
screen reads. Files and vectors are removed after that commit; if one of them fails, the
counts say so. Running the purge again removes what is left: by --session id (files and
vectors are looked up by id even when the rows are already gone), or by --older-than, which
also sweeps files and vectors whose session row no longer exists (`orphan_ids`).

Two kinds of session are skipped, so the purge never races a candidate or the worker:
- an answer is still being scored (the worker would write to a deleted turn);
- with `skip_open`, the candidate can still answer: the session is active and its candidate
  token has not expired. No new answer can arrive for any other session.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel
from sqlmodel import Session, col, delete, func, select

from app.cv import MEDIA_TYPES, cv_path
from app.errors import CvNotFoundError
from app.interview.models import (
    ApplicationReceipt,
    CandidateCV,
    CandidateProfile,
    HumanScore,
    InterviewSession,
    ReviewEvent,
    SessionStatus,
    ShortlistEntry,
    Turn,
    TurnStatus,
)
from app.retrieval.store import VectorStore

log = logging.getLogger(__name__)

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
_CHUNK = 500  # ids per IN (...) list: SQLite caps the number of values in one statement
# Applying writes the CV file just before its row is committed; a younger file is not an orphan.
ORPHAN_GRACE = timedelta(hours=1)


class PurgeCounts(BaseModel):
    """What one purge removed (or would remove). Counts only: no ids, names or text."""

    sessions: int = 0
    skipped_scoring: int = 0
    skipped_open: int = 0
    rows: int = 0
    cv_files: int = 0
    answer_vectors: int = 0
    file_errors: int = 0


def _chunks(ids: Sequence[str]) -> Iterator[Sequence[str]]:
    for start in range(0, len(ids), _CHUNK):
        yield ids[start : start + _CHUNK]


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)  # SQLite drops the zone


def sessions_older_than(db: Session, days: int, now: datetime | None = None) -> list[str]:
    """Ids of sessions created more than `days` days ago."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    return list(
        db.exec(select(InterviewSession.id).where(col(InterviewSession.created_at) < cutoff))
    )


def _existing(db: Session, ids: Sequence[str]) -> set[str]:
    found: set[str] = set()
    for part in _chunks(ids):
        found.update(db.exec(select(InterviewSession.id).where(col(InterviewSession.id).in_(part))))
    return found


def _being_scored(db: Session, ids: Sequence[str]) -> set[str]:
    found: set[str] = set()
    for part in _chunks(ids):
        found.update(
            db.exec(
                select(Turn.session_id)
                .where(col(Turn.session_id).in_(part))
                .where(col(Turn.status) == TurnStatus.SCORING.value)
            )
        )
    return found


def _still_open(db: Session, ids: Sequence[str], now: datetime) -> set[str]:
    """Active sessions whose candidate token is still valid: the candidate may yet answer."""
    found: set[str] = set()
    for part in _chunks(ids):
        rows = db.exec(
            select(InterviewSession.id, InterviewSession.candidate_token_expires)
            .where(col(InterviewSession.id).in_(part))
            .where(col(InterviewSession.status) == SessionStatus.ACTIVE.value)
        )
        found.update(sid for sid, expires in rows if expires and _aware(expires) > now)
    return found


def orphan_ids(
    db: Session, cv_dir: Path, answer_index: VectorStore | None, now: datetime | None = None
) -> list[str]:
    """Session ids that still have a CV file or answer vectors but no session row: what is
    left when the file step of an earlier purge failed. CV files under an hour old are left
    alone (see ORPHAN_GRACE)."""
    cutoff = (now or datetime.now(UTC)) - ORPHAN_GRACE
    candidates: set[str] = set()
    if cv_dir.is_dir():
        for path in cv_dir.iterdir():
            modified = datetime.fromtimestamp(path.stat().st_mtime, UTC)
            if path.suffix.lstrip(".") in MEDIA_TYPES and modified < cutoff:
                candidates.add(path.stem)
    if answer_index is not None:
        # answer vector ids are "<session>:<turn>:<hash>"
        candidates.update(doc_id.split(":", 1)[0] for doc_id in answer_index.ids())
    return sorted(candidates - _existing(db, sorted(candidates)))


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


def _count_rows(db: Session, ids: Sequence[str]) -> int:
    total = 0
    for part in _chunks(ids):
        for table in (*_CHILD_TABLES, InterviewSession):
            key = InterviewSession.id if table is InterviewSession else table.session_id
            query = select(func.count()).select_from(table).where(col(key).in_(part))
            total += db.exec(query).one()
    return total


def _delete_rows(db: Session, ids: Sequence[str]) -> int:
    """Every row for these sessions, in one transaction (one commit at the end)."""
    total = 0
    for part in _chunks(ids):
        for table in _CHILD_TABLES:
            total += db.exec(  # type: ignore[call-overload]
                delete(table).where(col(table.session_id).in_(part))
            ).rowcount
        total += db.exec(  # type: ignore[call-overload]
            delete(InterviewSession).where(col(InterviewSession.id).in_(part))
        ).rowcount
    db.commit()
    return total


def purge_sessions(
    db: Session,
    session_ids: Sequence[str],
    cv_dir: Path,
    answer_index: VectorStore | None,
    dry_run: bool = False,
    skip_open: bool = True,
    now: datetime | None = None,
) -> PurgeCounts:
    """Remove everything stored for these sessions. `dry_run` counts without deleting.
    `skip_open=False` also removes interviews a candidate could still continue (a deletion
    asked for by id); their next request then gets 404."""
    wanted = sorted(set(session_ids))
    scoring = _being_scored(db, wanted)
    still_open = _still_open(db, wanted, now or datetime.now(UTC)) if skip_open else set()
    still_open -= scoring
    targets = set(wanted) - scoring - still_open
    ids = sorted(_existing(db, sorted(targets)))
    counts = PurgeCounts(
        sessions=len(ids), skipped_scoring=len(scoring), skipped_open=len(still_open)
    )
    cv_files = _cv_files(cv_dir, targets)
    vector_ids = [
        doc_id
        for doc_id in (answer_index.ids() if answer_index else set())
        if doc_id.split(":", 1)[0] in targets
    ]
    if dry_run:
        counts.rows = _count_rows(db, ids)
        counts.cv_files, counts.answer_vectors = len(cv_files), len(vector_ids)
        return counts

    if ids:
        counts.rows = _delete_rows(db, ids)
    for path in cv_files:
        try:
            path.unlink()
            counts.cv_files += 1
        except OSError as exc:
            log.warning("purge: a CV file could not be deleted (%s)", type(exc).__name__)
            counts.file_errors += 1
    if answer_index is not None and vector_ids:
        try:
            counts.answer_vectors = answer_index.delete(vector_ids)
        except Exception as exc:  # the vector store's own errors vary by version
            log.warning("purge: answer vectors could not be deleted (%s)", type(exc).__name__)
            counts.file_errors += 1
    return counts
