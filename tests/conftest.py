"""Shared fixtures. Everything here uses FakeEmbedder: no model download, no network."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from app.config import get_settings
from app.kb.ingest import ingest
from app.kb.loader import load_bank
from app.kb.schema import QuestionBank
from app.retrieval.embedder import FakeEmbedder
from app.retrieval.store import VectorStore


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
