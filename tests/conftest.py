"""Shared fixtures.

- Retrieval uses FakeEmbedder (no model download, no network).
- The LLM is always FakeLLMClient: tests never call a real model.
- Masking uses the real Presidio + spaCy model, installed locally by `make install`.
  It loads once per test run (a few seconds) because masking is a hard rule we must test
  for real, not with a fake.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterator
from typing import Any

import pytest
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.api import app
from app.config import get_settings
from app.kb.ingest import ingest
from app.kb.loader import load_bank
from app.kb.schema import QuestionBank
from app.masking import Masker, bank_words, load_colleges, load_tech_terms
from app.retrieval.embedder import FakeEmbedder
from app.retrieval.store import VectorStore
from app.search_limit import ApplicationBudget


@pytest.fixture(autouse=True)
def _fresh_application_budget() -> None:
    """The application limit counts per server process; give every test a fresh minute."""
    app.state.application_budget = ApplicationBudget()


def make_question(**overrides: Any) -> dict[str, Any]:
    q: dict[str, Any] = {
        "id": "backend-python-001",
        "role": "backend",
        "topic": "python",
        "difficulty": 2,
        "question": "What is the GIL?",
        "reference_answer": "A lock that lets one thread run Python bytecode at a time.",
        "rubric": [
            {"id": "backend-python-001-r1", "criterion": "One thread runs bytecode at a time"},
            {"id": "backend-python-001-r2", "criterion": "Released during blocking I/O"},
        ],
    }
    q.update(overrides)
    return q


def make_bank(*questions: dict[str, Any]) -> dict[str, Any]:
    return {"version": 1, "questions": [copy.deepcopy(q) for q in questions]}


@pytest.fixture(scope="session")
def real_bank() -> QuestionBank:
    return load_bank(get_settings().bank_path)


@pytest.fixture(scope="session")
def fake_store(tmp_path_factory: pytest.TempPathFactory, real_bank: QuestionBank) -> VectorStore:
    """The real question bank, ingested once into a temporary Chroma folder."""
    store = VectorStore(tmp_path_factory.mktemp("chroma"), FakeEmbedder(), "test_bank")
    ingest(real_bank, store)
    return store


@pytest.fixture(scope="session")
def masker(real_bank: QuestionBank) -> Masker:
    s = get_settings()
    texts = [
        t
        for q in real_bank.questions
        for t in (q.question, q.reference_answer, *(r.criterion for r in q.rubric))
    ]
    allow = load_tech_terms(s.tech_terms_path, bank_words(texts))
    return Masker(load_colleges(s.colleges_path), allow, s.spacy_model)


@pytest.fixture
def db() -> Iterator[Session]:
    """A fresh in-memory SQLite database per test."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()


# ---- fake LLM replies -------------------------------------------------------------------------

_RUBRIC_ID_RE = re.compile(r"^- \[([^\]]+)\]", re.MULTILINE)
_ANSWER_RE = re.compile(r"<candidate_answer>\n(.*)\n</candidate_answer>", re.DOTALL)


def grounded_reply(score: int = 4) -> Any:
    """A FakeLLMClient reply function that scores every rubric item it was shown, quoting the
    first four words of the (masked) answer, so the grounding check accepts it."""

    def reply(system: str, user: str, schema: dict[str, Any]) -> str:
        ids = _RUBRIC_ID_RE.findall(user)
        answer = _ANSWER_RE.search(user)
        assert answer is not None, "prompt must contain the answer inside delimiters"
        quote = " ".join(answer.group(1).split()[:4])
        items = [
            {"rubric_id": i, "score": score, "evidence_quotes": [quote], "rationale": "ok"}
            for i in ids
        ]
        return json.dumps({"items": items})

    return reply
