"""Panel-only HTTP routes: session list, report, and the panel's own scores.

Every route here needs the panel token (header `X-Panel-Token`), so a candidate holding a
session id still cannot read scores. Errors are raised as module exceptions; app/api.py turns
them into HTTP responses.
"""

from __future__ import annotations

import logging
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlmodel import Session

from app.config import get_settings
from app.db import get_db
from app.errors import ConfigError, PanelAuthError
from app.interview.panel import SessionSummary, list_sessions, save_human_scores, session_report
from app.report import SessionReport

log = logging.getLogger(__name__)

# A short token can be guessed by trying many; 24+ characters (e.g. secrets.token_urlsafe(32))
# makes guessing impractical even without a rate limit.
MIN_PANEL_TOKEN_LEN = 24


def require_panel(x_panel_token: Annotated[str | None, Header()] = None) -> None:
    """Allow the request only with the right panel token. Fails closed if none is set."""
    expected = get_settings().panel_token
    if expected is None or len(expected) < MIN_PANEL_TOKEN_LEN:
        # Details go to the server log only; the caller learns nothing about the setup.
        log.warning(
            "panel disabled: BEACON_PANEL_TOKEN is unset or shorter than %d characters",
            MIN_PANEL_TOKEN_LEN,
        )
        raise ConfigError("panel access is not available")
    # compare_digest: the comparison takes the same time however many characters match
    if x_panel_token is None or not secrets.compare_digest(
        x_panel_token.encode(), expected.encode()
    ):
        raise PanelAuthError("a valid panel token is required")


class HumanScoreIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rubric_id: str = Field(min_length=1, max_length=80)
    # StrictInt: `true` or `3.0` are rejected, not quietly stored as 1 or 3. None clears it.
    score: StrictInt | None = Field(ge=0, le=5)


class HumanScoresRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scores: list[HumanScoreIn] = Field(min_length=1, max_length=100)


class HumanScoresOut(BaseModel):
    human_scores: dict[str, int]


DbDep = Annotated[Session, Depends(get_db)]
router = APIRouter(dependencies=[Depends(require_panel)], tags=["panel"])


@router.get("/sessions")
def sessions(
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[SessionSummary]:
    return list_sessions(db, limit=limit, offset=offset)


@router.get("/sessions/{session_id}/report")
def report(session_id: str, db: DbDep) -> SessionReport:
    # Database only: the report must load even if the index or the LLM is down.
    return session_report(db, session_id)


@router.put("/sessions/{session_id}/human-scores")
def put_human_scores(session_id: str, body: HumanScoresRequest, db: DbDep) -> HumanScoresOut:
    saved = save_human_scores(db, session_id, [(s.rubric_id, s.score) for s in body.scores])
    return HumanScoresOut(human_scores=saved)
