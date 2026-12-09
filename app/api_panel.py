"""Panel-only HTTP routes: session list, report, and the panel's own scores.

Every route here needs the panel token (header `X-Panel-Token`), so a candidate holding a
session id still cannot read scores. Errors are raised as module exceptions; app/api.py turns
them into HTTP responses.
"""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session

from app.config import get_settings
from app.db import get_db
from app.errors import ConfigError, PanelAuthError
from app.interview.panel import SessionSummary, list_sessions, save_human_scores, session_report
from app.report import SessionReport


def require_panel(x_panel_token: Annotated[str | None, Header()] = None) -> None:
    """Allow the request only with the right panel token. Fails closed if none is set."""
    expected = get_settings().panel_token
    if expected is None:
        raise ConfigError("panel access is not configured: set BEACON_PANEL_TOKEN in .env")
    # compare_digest: the comparison takes the same time however many characters match
    if x_panel_token is None or not secrets.compare_digest(
        x_panel_token.encode(), expected.encode()
    ):
        raise PanelAuthError("a valid panel token is required")


class HumanScoreIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rubric_id: str = Field(min_length=1, max_length=80)
    score: int | None = Field(ge=0, le=5)  # None clears the score


class HumanScoresRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scores: list[HumanScoreIn] = Field(min_length=1, max_length=100)


class HumanScoresOut(BaseModel):
    human_scores: dict[str, int]


DbDep = Annotated[Session, Depends(get_db)]
router = APIRouter(dependencies=[Depends(require_panel)], tags=["panel"])


@router.get("/sessions")
def sessions(db: DbDep) -> list[SessionSummary]:
    return list_sessions(db)


@router.get("/sessions/{session_id}/report")
def report(session_id: str, db: DbDep) -> SessionReport:
    # Database only: the report must load even if the index or the LLM is down.
    return session_report(db, session_id)


@router.put("/sessions/{session_id}/human-scores")
def put_human_scores(session_id: str, body: HumanScoresRequest, db: DbDep) -> HumanScoresOut:
    saved = save_human_scores(db, session_id, [(s.rubric_id, s.score) for s in body.scores])
    return HumanScoresOut(human_scores=saved)
