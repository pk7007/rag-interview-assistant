"""Pydantic models for the question bank (data/question_bank.json).

Rubric items carry their own ids (`<qid>-r<n>`) so the Phase 2 grounding check can verify
that every score refers to a rubric item that was actually retrieved for that question.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_QID_RE = re.compile(r"^(backend|data|ml)-[a-z0-9_]+-\d{3}$")


class Role(StrEnum):
    BACKEND = "backend"
    DATA = "data"
    ML = "ml"


class RubricItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    criterion: str = Field(min_length=5)


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    role: Role
    topic: str = Field(pattern=r"^[a-z0-9_]+$")
    difficulty: int = Field(ge=1, le=3)
    question: str = Field(min_length=5)
    reference_answer: str = Field(min_length=10)
    rubric: list[RubricItem] = Field(min_length=2, max_length=6)
    tags: list[str] = Field(default_factory=list)
    source: str = "authored"

    @field_validator("id")
    @classmethod
    def _id_format(cls, v: str) -> str:
        if not _QID_RE.match(v):
            raise ValueError(f"id {v!r} must look like '<role>-<topic>-<nnn>'")
        return v

    @model_validator(mode="after")
    def _ids_consistent(self) -> Self:
        prefix = f"{self.role.value}-{self.topic}-"
        if not self.id.startswith(prefix):
            raise ValueError(f"id {self.id!r} must start with {prefix!r}")
        expected = [f"{self.id}-r{n}" for n in range(1, len(self.rubric) + 1)]
        actual = [r.id for r in self.rubric]
        if actual != expected:
            raise ValueError(f"rubric ids for {self.id} must be {expected}, got {actual}")
        return self


class QuestionBank(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int = Field(ge=1)
    note: str = ""
    questions: list[Question] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_question_ids(self) -> Self:
        seen: set[str] = set()
        for q in self.questions:
            if q.id in seen:
                raise ValueError(f"duplicate question id {q.id!r}")
            seen.add(q.id)
        return self
