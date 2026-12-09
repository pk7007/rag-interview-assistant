"""Panel-only HTTP routes: sign-in, the session list, the report, and each panelist's scores.

Every route except /panel/login needs `Authorization: Bearer <token>` from a panel sign-in, so a
candidate holding a session id still cannot read scores, and every score knows who entered it.
Errors are raised as module exceptions; app/api.py turns them into HTTP responses.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlmodel import Session

from app.auth import current_panelist, login, logout
from app.db import get_db
from app.interview.models import Panelist
from app.interview.panel import SessionSummary, list_sessions, save_human_scores, session_report
from app.report import SessionReport

DbDep = Annotated[Session, Depends(get_db)]
# auto_error=False: a missing header reaches current_panelist, which raises our own 401.
_bearer = HTTPBearer(auto_error=False)
BearerDep = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]


def require_panel(db: DbDep, credentials: BearerDep) -> Panelist:
    """The signed-in panelist, or a 401 (via PanelAuthError)."""
    return current_panelist(db, credentials.credentials if credentials else None)


PanelistDep = Annotated[Panelist, Depends(require_panel)]


# ---- request / response models -------------------------------------------------------------


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)  # cap: scrypt cost grows with length


class PanelistOut(BaseModel):
    username: str
    display_name: str


class LoginOut(BaseModel):
    token: str
    expires_at: datetime
    panelist: PanelistOut


class HumanScoreIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rubric_id: str = Field(min_length=1, max_length=80)
    # StrictInt: `true` or `3.0` are rejected, not quietly stored as 1 or 3. None clears it.
    score: StrictInt | None = Field(ge=0, le=5)


class HumanScoresRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scores: list[HumanScoreIn] = Field(min_length=1, max_length=100)


class HumanScoresOut(BaseModel):
    human_scores: dict[str, int]  # the caller's own scores only


def _panelist_out(p: Panelist) -> PanelistOut:
    return PanelistOut(username=p.username, display_name=p.display_name)


# ---- routes ---------------------------------------------------------------------------------

auth_router = APIRouter(prefix="/panel", tags=["panel sign-in"])
router = APIRouter(tags=["panel"])


@auth_router.post("/login")
def panel_login(body: LoginRequest, db: DbDep) -> LoginOut:
    token, panelist, expires_at = login(db, body.username, body.password)
    return LoginOut(token=token, expires_at=expires_at, panelist=_panelist_out(panelist))


@auth_router.post("/logout", status_code=204)
def panel_logout(db: DbDep, credentials: BearerDep, panelist: PanelistDep) -> None:
    assert credentials is not None  # require_panel already rejected a missing token
    logout(db, credentials.credentials)


@auth_router.get("/me")
def panel_me(panelist: PanelistDep) -> PanelistOut:
    return _panelist_out(panelist)


@router.get("/sessions")
def sessions(
    db: DbDep,
    panelist: PanelistDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[SessionSummary]:
    return list_sessions(db, limit=limit, offset=offset)


@router.get("/sessions/{session_id}/report")
def report(session_id: str, db: DbDep, panelist: PanelistDep) -> SessionReport:
    # Database only: the report must load even if the index or the LLM is down.
    assert panelist.id is not None
    return session_report(db, session_id, viewer_id=panelist.id)


@router.put("/sessions/{session_id}/human-scores")
def put_human_scores(
    session_id: str, body: HumanScoresRequest, db: DbDep, panelist: PanelistDep
) -> HumanScoresOut:
    assert panelist.id is not None
    saved = save_human_scores(
        db, session_id, panelist.id, [(s.rubric_id, s.score) for s in body.scores]
    )
    return HumanScoresOut(human_scores=saved)
