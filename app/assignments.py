"""Panel access by position (P04): a panelist sees only applications for positions assigned to
them on the command line (scripts/panelist.py assign/unassign).

Every panel route asks this module, so the rule lives in one place:
- lists and searches are filtered to `allowed_req_ids`;
- a single application outside those positions raises the same "no such session" error as an
  unknown id (404), so the panel cannot tell that it exists.
A panelist with no assignments sees nothing. Sessions without an application form (made before
the candidate portal) have no position, so no panelist sees them.
"""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, delete, select

from app.errors import PanelistError, SessionNotFoundError
from app.interview.models import CandidateProfile, PanelAssignment, Panelist


def allowed_req_ids(db: Session, panelist_id: int) -> set[str]:
    """The positions this panelist reviews."""
    rows = db.exec(select(PanelAssignment.req_id).where(PanelAssignment.panelist_id == panelist_id))
    return set(rows)


def require_session_access(db: Session, panelist_id: int, session_id: str) -> None:
    """Raise SessionNotFoundError unless the session's position is assigned to the panelist."""
    # One query: the session's application form joined to this panelist's assignments. No row
    # means no form (sessions from before the portal) or a position not assigned: both 404.
    allowed = db.exec(
        select(CandidateProfile.session_id)
        .join(PanelAssignment, col(PanelAssignment.req_id) == col(CandidateProfile.req_id))
        .where(CandidateProfile.session_id == session_id)
        .where(PanelAssignment.panelist_id == panelist_id)
    ).first()
    if allowed is None:
        raise SessionNotFoundError(f"no session {session_id!r}")


# ---- command line (scripts/panelist.py) ------------------------------------------------------


def _panelist(db: Session, username: str) -> Panelist:
    username = username.strip().lower()  # the same normalisation as create_panelist
    panelist = db.exec(select(Panelist).where(Panelist.username == username)).first()
    if panelist is None or panelist.id is None:
        raise PanelistError(f"no panelist {username!r}")
    return panelist


def assign(db: Session, username: str, req_id: str) -> bool:
    """Let the panelist review `req_id`. False if it was already assigned."""
    panelist = _panelist(db, username)
    db.add(PanelAssignment(panelist_id=panelist.id, req_id=req_id))  # type: ignore[arg-type]
    try:
        db.commit()
    except IntegrityError:  # the unique (panelist, position) pair is the guard
        db.rollback()
        return False
    return True


def unassign(db: Session, username: str, req_id: str) -> bool:
    """Stop the panelist reviewing `req_id`. False if it was not assigned."""
    panelist = _panelist(db, username)
    result = db.exec(  # type: ignore[call-overload]
        delete(PanelAssignment).where(
            col(PanelAssignment.panelist_id) == panelist.id,
            col(PanelAssignment.req_id) == req_id,
        )
    )
    db.commit()
    return bool(result.rowcount)


def list_assignments(db: Session) -> list[tuple[str, str]]:
    """(username, req_id) pairs, sorted."""
    rows = db.exec(
        select(Panelist.username, PanelAssignment.req_id)
        .join(Panelist, col(Panelist.id) == col(PanelAssignment.panelist_id))
        .order_by(col(Panelist.username), col(PanelAssignment.req_id))
    )
    return [(username, req_id) for username, req_id in rows]
