"""Panel-only HTTP routes: sign-in, the session list, the report, and each panelist's scores.

Every route except /panel/login needs `Authorization: Bearer <token>` from a panel sign-in, so a
candidate holding a session id still cannot read scores, and every score knows who entered it.
Errors are raised as module exceptions; app/api.py turns them into HTTP responses.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlmodel import Session

from app.assignments import allowed_req_ids, require_session_access
from app.auth import MAX_PASSWORD_LEN, current_panelist, login, logout
from app.cv import MEDIA_TYPES
from app.db import get_db
from app.deps import (
    get_answer_index,
    get_cv_dir,
    get_masker_dep,
    get_reranker,
)
from app.errors import PanelAuthError
from app.interview.answer_search import AnswerHit, search_answers
from app.interview.discovery import remove_placeholders
from app.interview.models import Panelist
from app.interview.panel import (
    SessionSummary,
    list_sessions,
    save_human_scores,
    session_report,
    stored_cv,
)
from app.kb.schema import Role
from app.masking import Masker
from app.report import SessionReport
from app.retrieval.hybrid import Reranker
from app.retrieval.store import VectorStore

DbDep = Annotated[Session, Depends(get_db)]
CvDirDep = Annotated[Path, Depends(get_cv_dir)]
# auto_error=False: a missing header reaches current_panelist, which raises our own 401.
_bearer = HTTPBearer(auto_error=False)
BearerDep = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]


def require_panel(db: DbDep, credentials: BearerDep) -> Panelist:
    """The signed-in panelist, or a 401 (via PanelAuthError)."""
    panelist = current_panelist(db, credentials.credentials if credentials else None)
    if panelist.id is None:  # stored rows always have an id; explicit instead of `assert`
        raise PanelAuthError("sign in to the panel first")
    return panelist


def _id(panelist: Panelist) -> int:
    if panelist.id is None:
        raise PanelAuthError("sign in to the panel first")
    return panelist.id


PanelistDep = Annotated[Panelist, Depends(require_panel)]


def require_session_panel(session_id: str, db: DbDep, panelist: PanelistDep) -> Panelist:
    """The signed-in panelist, if the session's position is assigned to them; otherwise the
    same 404 as an unknown session (app/assignments.py)."""
    require_session_access(db, _id(panelist), session_id)
    return panelist


# For routes with {session_id} in the path: sign-in plus access to that application.
ScopedPanelistDep = Annotated[Panelist, Depends(require_session_panel)]


# ---- request / response models -------------------------------------------------------------


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LEN)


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


def _no_store(response: Response) -> None:
    """Every panel response holds tokens, names or scores: keep all of them out of caches."""
    response.headers["Cache-Control"] = "no-store"


auth_router = APIRouter(prefix="/panel", tags=["panel sign-in"], dependencies=[Depends(_no_store)])
router = APIRouter(tags=["panel"], dependencies=[Depends(_no_store)])


@auth_router.post("/login")
def panel_login(body: LoginRequest, db: DbDep, response: Response) -> LoginOut:
    token, panelist, expires_at = login(db, body.username, body.password)
    response.headers["Cache-Control"] = "no-store"  # the body carries a sign-in token
    return LoginOut(token=token, expires_at=expires_at, panelist=_panelist_out(panelist))


@auth_router.post("/logout", status_code=204)
def panel_logout(db: DbDep, credentials: BearerDep, panelist: PanelistDep) -> None:
    if credentials is None:  # require_panel has already refused this; kept explicit anyway
        raise PanelAuthError("sign in to the panel first")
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
    return list_sessions(db, limit=limit, offset=offset, req_ids=allowed_req_ids(db, _id(panelist)))


class AnswerSearchRequest(BaseModel):
    """A panel search. Sent as a POST body, not a query string, so what a panelist types (it
    may be a candidate's name) never lands in the server's access log."""

    model_config = ConfigDict(extra="forbid")

    q: str = Field(min_length=1, max_length=200, pattern=r"\S")  # not only spaces
    role: Role | None = None
    req_id: str | None = Field(default=None, max_length=20)
    needs_review: bool | None = None


@router.post("/search/answers")
def search_answers_route(
    request: Request,
    body: AnswerSearchRequest,
    db: DbDep,
    panelist: PanelistDep,
    index: Annotated[VectorStore, Depends(get_answer_index)],
    reranker: Annotated[Reranker, Depends(get_reranker)],
    masker: Annotated[Masker, Depends(get_masker_dep)],
    response: Response,
) -> list[AnswerHit]:
    """Answers relevant to `q` (hybrid search + rerank), most relevant first. Ordered by
    relevance to the search, never by AI score: the panel decides, not the app."""
    response.headers["Cache-Control"] = "no-store"  # names and answers: keep out of caches
    request.app.state.search_budget.consume(_id(panelist))
    # A placeholder like PERSON_1 would itself match unrelated masked answers. Same helper as
    # the Compare search, so the two never drift apart if the placeholder format changes.
    query = remove_placeholders(masker.mask(body.q).text)
    if not any(c.isalnum() for c in query):
        return []
    return search_answers(
        db,
        index,
        query,
        reranker,
        role=body.role.value if body.role else None,
        req_id=body.req_id,
        needs_review=body.needs_review,
        req_ids=allowed_req_ids(db, _id(panelist)),
    )


@router.get("/sessions/{session_id}/report")
def report(
    session_id: str, db: DbDep, panelist: ScopedPanelistDep, response: Response
) -> SessionReport:
    # Database only: the report must load even if the index or the LLM is down.
    response.headers["Cache-Control"] = "no-store"  # personal data: keep out of caches
    return session_report(db, session_id, viewer_id=_id(panelist))


@router.get(
    "/sessions/{session_id}/cv",
    response_class=Response,
    responses={
        200: {
            "description": "The CV file, as an attachment",
            "content": {media_type: {} for media_type in MEDIA_TYPES.values()},
        },
        401: {"description": "Not signed in to the panel"},
        404: {"description": "No CV for this session"},
    },
)
def download_cv(
    session_id: str, db: DbDep, panelist: ScopedPanelistDep, cv_dir: CvDirDep
) -> Response:
    """The candidate's CV, as an attachment. nosniff plus the stored type means the browser
    saves it and never runs it; no-store keeps personal data out of shared caches."""
    record, data = stored_cv(db, cv_dir, session_id)
    filename = quote(record.filename, safe="")
    return Response(
        data,
        media_type=MEDIA_TYPES[record.kind],
        headers={
            "Content-Disposition": f"attachment; filename*=utf-8''{filename}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.put("/sessions/{session_id}/human-scores")
def put_human_scores(
    session_id: str, body: HumanScoresRequest, db: DbDep, panelist: ScopedPanelistDep
) -> HumanScoresOut:
    saved = save_human_scores(
        db, session_id, _id(panelist), [(s.rubric_id, s.score) for s in body.scores]
    )
    return HumanScoresOut(human_scores=saved)
