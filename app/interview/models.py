"""Database tables (SQLModel on SQLite).

Privacy: a Turn stores only the MASKED answer. The raw answer is never written anywhere.
Scoring details are stored as a JSON string to keep the schema simple for a prototype.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel


def _now() -> datetime:
    return datetime.now(UTC)


class SessionStatus(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"


class TurnStatus(StrEnum):
    ASKED = "asked"
    SCORING = "scoring"  # an answer was received and is being scored (blocks a 2nd submit)
    ANSWERED = "answered"


class InterviewSession(SQLModel, table=True):
    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    role: str
    num_questions: int
    current_difficulty: int
    seed: int  # makes question choice reproducible for this session
    status: str = SessionStatus.ACTIVE.value
    created_at: datetime = Field(default_factory=_now)


class Turn(SQLModel, table=True):
    # Two requests racing to add "question 3" cannot both succeed.
    __table_args__ = (UniqueConstraint("session_id", "position"),)

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(foreign_key="interviewsession.id", index=True)
    position: int  # 1-based order within the session
    qid: str
    question: str
    topic: str
    difficulty: int
    status: str = TurnStatus.ASKED.value
    masked_answer: str | None = None
    mask_counts_json: str | None = None  # e.g. {"PERSON": 1}; counts only, never values
    grounded_items_json: str | None = None  # list of GroundedItem as JSON
    # mean rubric score, only when EVERY rubric item passed grounding; else None (human review)
    question_score: float | None = None
    needs_human_review: bool = False
    review_reason: str | None = None
    asked_at: datetime = Field(default_factory=_now)
    answered_at: datetime | None = None


class HumanScore(SQLModel, table=True):
    """A panel member's own score for one rubric item. Only people write these (CLAUDE.md)."""

    __table_args__ = (UniqueConstraint("session_id", "rubric_id"),)

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(foreign_key="interviewsession.id", index=True)
    rubric_id: str
    score: int = Field(ge=0, le=5)
    updated_at: datetime = Field(default_factory=_now)
