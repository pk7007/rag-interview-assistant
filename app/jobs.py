"""Open positions for the candidate portal (dummy postings in data/jobs.json).

Each posting maps to one question-bank role, so the interview that follows asks questions for
that role. Prep suggestions come straight from the bank's topics and tags: no AI involved.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
)

from app.errors import BankValidationError, JobClosedError, JobNotFoundError
from app.kb.schema import QuestionBank, Role

MAX_CONCEPTS = 6  # concepts listed per topic on the suggestions screen
REQ_ID_PATTERN = r"^REQ-\d{4}$"  # position ids; scripts/panelist.py checks the same shape
_ACRONYMS = {"sql", "api", "etl", "http", "rest", "ml"}

# Form field rules. No angle brackets or control characters in names: they are shown to the
# panel, and React escapes them anyway, but there is no reason to accept them.
_Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=50, pattern=r"^[^<>\x00-\x1f]+$"
    ),
]
_Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, max_length=254, pattern=r"^[^@\s<>]+@[^@\s<>]+\.[A-Za-z]{2,}$"
    ),
]
_Phone = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9][0-9 ()-]{6,19}$")
]
Experience = Literal["0-1 years", "1-3 years", "3-5 years", "5-8 years", "8+ years"]


class CandidateIn(BaseModel):
    """The application form. Dummy details only in this prototype (CLAUDE.md)."""

    model_config = ConfigDict(extra="forbid")

    first_name: _Name
    last_name: _Name
    email: _Email
    phone: _Phone
    experience: Experience
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class Job(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    req_id: str = Field(pattern=REQ_ID_PATTERN)
    title: str = Field(min_length=3, max_length=80)
    role: Role
    experience: str = Field(min_length=1, max_length=30)
    location: str = Field(min_length=1, max_length=40)
    posted_at: date
    apply_before: date
    num_questions: int = Field(ge=1, le=10)
    description: tuple[str, ...] = Field(min_length=1, max_length=12)


class JobBoard(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int
    note: str
    jobs: tuple[Job, ...] = Field(min_length=1)

    @field_validator("jobs")
    @classmethod
    def _unique_ids(cls, jobs: tuple[Job, ...]) -> tuple[Job, ...]:
        ids = [j.req_id for j in jobs]
        if len(ids) != len(set(ids)):
            raise ValueError("req_id values must be unique")
        return jobs

    def get(self, req_id: str) -> Job:
        for job in self.jobs:
            if job.req_id == req_id:
                return job
        raise JobNotFoundError(f"no open position {req_id!r}")

    def open_jobs(self, today: date) -> list[Job]:
        """Positions still taking applications (apply_before is the last day), newest first."""
        return sorted(
            (j for j in self.jobs if j.apply_before >= today),
            key=lambda j: (j.posted_at, j.req_id),
            reverse=True,
        )

    def get_open(self, req_id: str, today: date) -> Job:
        """The position, if it is still taking applications."""
        job = self.get(req_id)
        if job.apply_before < today:
            raise JobClosedError(f"position {req_id!r} closed on {job.apply_before.isoformat()}")
        return job


class PrepTopic(BaseModel):
    """One area to revise before the round, e.g. SQL: modeling, performance, ..."""

    model_config = ConfigDict(frozen=True)

    topic: str
    concepts: list[str]


@lru_cache(maxsize=4)
def load_jobs(path: Path) -> JobBoard:
    """Read and validate the job board. An invalid file is a clear error, not a crash."""
    try:
        return JobBoard.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError) as exc:
        raise BankValidationError(f"{path.name} is missing or invalid: {exc}") from exc


def label(word: str) -> str:
    """'deep_learning' -> 'Deep learning', 'api_design' -> 'API design', 'sql' -> 'SQL'."""
    words = word.replace("_", " ").replace("-", " ").split()
    words = [w.upper() if w in _ACRONYMS else w for w in words]
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def prep_topics(bank: QuestionBank, role: Role) -> list[PrepTopic]:
    """The bank's topics for `role`, each with its most common tags as concepts to revise."""
    tags: dict[str, Counter[str]] = defaultdict(Counter)
    for q in bank.questions:
        if q.role == role:
            tags[q.topic].update(q.tags)
    return [
        PrepTopic(
            topic=label(topic),
            concepts=[label(tag) for tag, _ in tags[topic].most_common(MAX_CONCEPTS)],
        )
        for topic in sorted(tags)
    ]
