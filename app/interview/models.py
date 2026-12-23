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
    # Candidate access (app/candidate_auth.py): SHA-256 of the token, never the token itself.
    candidate_token_hash: str | None = None
    candidate_token_expires: datetime | None = None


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
    # The rubric exactly as retrieved when the question was asked (JSON). Scoring and manual
    # review use it, so a later bank edit cannot change which rubric this answer is judged by.
    rubric_json: str | None = None
    # Bumped by each panel "score again"; a scoring job only stores the result of its own
    # attempt, so an old job finishing late cannot overwrite a newer one.
    scoring_attempt: int = 0
    asked_at: datetime = Field(default_factory=_now)
    answered_at: datetime | None = None


class ApplicationReceipt(SQLModel, table=True):
    """One application per random browser key. No extra copy of applicant data."""

    key_digest: str = Field(primary_key=True)
    session_id: str = Field(foreign_key="interviewsession.id", unique=True)


class CandidateProfile(SQLModel, table=True):
    """What the candidate typed on the application form (dummy data only in this prototype).

    Panel-only: shown in the panel report, never sent to the LLM, the embeddings or the logs,
    and never returned to candidate screens. Panel discovery uses these values only to blank
    the applicant's own identifiers out of CV text before that text is masked.
    """

    session_id: str = Field(foreign_key="interviewsession.id", primary_key=True)
    req_id: str
    job_title: str
    first_name: str
    last_name: str
    email: str
    phone: str
    experience: str
    message: str
    created_at: datetime = Field(default_factory=_now)


class CandidateCV(SQLModel, table=True):
    """Facts about an uploaded CV. The file itself is in Settings.cv_dir as <session_id>.<kind>
    (app/cv.py). Panel discovery can extract and mask excerpts for local retrieval."""

    session_id: str = Field(foreign_key="interviewsession.id", primary_key=True)
    filename: str  # cleaned display name, never a path
    kind: str  # "pdf" or "docx"
    size: int
    sha256: str
    created_at: datetime = Field(default_factory=_now)


class Panelist(SQLModel, table=True):
    """A panel member who can sign in. Created with `tasks.py panelist add`, never by the web."""

    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(unique=True, index=True)
    display_name: str
    password_hash: str  # scrypt; the password itself is never stored (app/auth.py)
    active: bool = True
    failed_logins: int = 0  # consecutive wrong passwords; reset on a good login
    locked_until: datetime | None = None
    created_at: datetime = Field(default_factory=_now)


class PanelLogin(SQLModel, table=True):
    """One signed-in browser. Only a SHA-256 of the token is kept, so a copied database file
    holds no token that could be used to sign in."""

    token_hash: str = Field(primary_key=True)
    panelist_id: int = Field(foreign_key="panelist.id", index=True)
    expires_at: datetime


class HumanScore(SQLModel, table=True):
    """One panelist's own score for one rubric item. Only people write these (CLAUDE.md).

    Each panelist scores separately, so the unique key includes the panelist.
    """

    __table_args__ = (UniqueConstraint("session_id", "rubric_id", "panelist_id"),)

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(foreign_key="interviewsession.id", index=True)
    rubric_id: str
    panelist_id: int = Field(foreign_key="panelist.id", index=True)
    score: int = Field(ge=0, le=5)
    updated_at: datetime = Field(default_factory=_now)


class PanelAssignment(SQLModel, table=True):
    """Which positions a panelist reviews (app/assignments.py). Set from the command line only;
    a panelist with no rows sees no applications."""

    __table_args__ = (UniqueConstraint("panelist_id", "req_id"),)

    id: int | None = Field(default=None, primary_key=True)
    panelist_id: int = Field(foreign_key="panelist.id", index=True)
    req_id: str


class ShortlistEntry(SQLModel, table=True):
    """One panelist's personal shortlist mark on one application (app/shortlist.py).
    Defined here so every process that opens the database creates the table."""

    __table_args__ = (UniqueConstraint("panelist_id", "session_id"),)

    id: int | None = Field(default=None, primary_key=True)
    panelist_id: int = Field(foreign_key="panelist.id")
    session_id: str = Field(foreign_key="interviewsession.id")


class ReviewEvent(SQLModel, table=True):
    """Write alongside a panel change. Never duplicate answer text or candidate details."""

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(foreign_key="interviewsession.id", index=True)
    panelist_id: int = Field(foreign_key="panelist.id")
    position: int
    rubric_id: str | None = None
    previous: int | None = None
    score: int | None = None
    retry_attempt: int | None = None
    created_at: datetime = Field(default_factory=_now)
