"""Personal panel shortlists. Only the signed-in reviewer can change their selections."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StrictBool
from sqlalchemy import delete
from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, col, select

from app.api_panel import DbDep, PanelistDep, _id, _no_store
from app.errors import SessionNotFoundError
from app.interview.models import InterviewSession, ShortlistEntry


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected: StrictBool


router = APIRouter(tags=["panel"], dependencies=[Depends(_no_store)])


def shortlisted(db: Session, panelist_id: int) -> list[str]:
    """Most recently added first. Repeating a selection preserves the original order."""
    query = (
        select(ShortlistEntry.session_id)
        .join(InterviewSession)
        .where(ShortlistEntry.panelist_id == panelist_id)
        .order_by(col(ShortlistEntry.id).desc())
    )
    return list(db.exec(query))


@router.get("/shortlist")
def get_shortlist(db: DbDep, panelist: PanelistDep) -> list[str]:
    return shortlisted(db, _id(panelist))


@router.put("/shortlist/{session_id}")
def set_selection(session_id: str, body: Selection, db: DbDep, panelist: PanelistDep) -> Selection:
    if db.get(InterviewSession, session_id) is None:
        raise SessionNotFoundError("No such interview session.")
    actor = _id(panelist)
    if body.selected:
        db.execute(
            insert(ShortlistEntry)
            .values(panelist_id=actor, session_id=session_id)
            .on_conflict_do_nothing(index_elements=["panelist_id", "session_id"])
        )
    else:
        db.execute(
            delete(ShortlistEntry).where(
                col(ShortlistEntry.panelist_id) == actor,
                col(ShortlistEntry.session_id) == session_id,
            )
        )
    db.commit()
    return body
