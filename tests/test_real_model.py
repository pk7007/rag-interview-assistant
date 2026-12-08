"""Integration test with the real embedding model. Slow: run with `make test-all`."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import get_settings
from app.kb.ingest import ingest
from app.kb.schema import QuestionBank
from app.retrieval.embedder import SentenceTransformerEmbedder
from app.retrieval.retriever import search_questions
from app.retrieval.store import VectorStore

pytestmark = pytest.mark.slow


def test_real_model_finds_gil_question(tmp_path: Path, real_bank: QuestionBank) -> None:
    store = VectorStore(tmp_path, SentenceTransformerEmbedder(get_settings().embed_model), "bank")
    ingest(real_bank, store)
    hits = search_questions(store, "explain python GIL", role="backend", k=3)
    assert "backend-python-001" in {h.qid for h in hits}
