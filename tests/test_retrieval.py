"""Store, ingest and the retrieval API, against a temporary Chroma folder with FakeEmbedder."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from app.errors import EmbedderMismatchError, IndexNotBuiltError, UnknownQuestionError
from app.kb.ingest import ingest
from app.kb.loader import bank_fingerprint
from app.kb.schema import QuestionBank, Role
from app.retrieval.embedder import FakeEmbedder
from app.retrieval.retriever import get_rubric, search_questions
from app.retrieval.store import VectorStore, build_where
from tests.conftest import make_bank, make_question

# ---- embedder -----------------------------------------------------------------------------


def test_fake_embedder_deterministic_and_normalized() -> None:
    e = FakeEmbedder(dim=64)
    m = e.embed(["hello world", "", "hello"])
    assert m.shape == (3, 64)
    assert m.dtype == np.float32
    assert np.linalg.norm(m[0]) == pytest.approx(1.0, rel=1e-5)
    assert not np.isnan(m).any()  # empty text must not produce NaN
    np.testing.assert_array_equal(m, e.embed(["hello world", "", "hello"]))


# ---- where clause -------------------------------------------------------------------------


def test_build_where_shapes() -> None:
    assert build_where({}) is None
    assert build_where({"role": None}) is None
    assert build_where({"role": "ml"}) == {"role": "ml"}
    assert build_where({"role": "ml", "difficulty": 2, "x": None}) == {
        "$and": [{"role": "ml"}, {"difficulty": 2}]
    }


# ---- ingest -------------------------------------------------------------------------------


def test_ingest_counts_and_is_idempotent(tmp_path: Path, real_bank: QuestionBank) -> None:
    store = VectorStore(tmp_path, FakeEmbedder(), "bank")
    expected = len(real_bank.questions) + sum(len(q.rubric) for q in real_bank.questions)
    assert ingest(real_bank, store) == expected
    assert ingest(real_bank, store) == expected  # second run: same count, no duplicates
    assert store.count() == expected


def test_reingest_removes_deleted_questions(tmp_path: Path) -> None:
    store = VectorStore(tmp_path, FakeEmbedder(), "bank")
    two = QuestionBank.model_validate(
        make_bank(
            make_question(),
            make_question(
                id="backend-python-002",
                rubric=[
                    {"id": "backend-python-002-r1", "criterion": "First criterion"},
                    {"id": "backend-python-002-r2", "criterion": "Second criterion"},
                ],
            ),
        )
    )
    ingest(two, store)
    one = QuestionBank.model_validate(make_bank(make_question()))
    assert ingest(one, store) == 3
    with pytest.raises(UnknownQuestionError):
        get_rubric(store, "backend-python-002")


def test_query_before_ingest_raises(tmp_path: Path) -> None:
    store = VectorStore(tmp_path, FakeEmbedder(), "empty")
    with pytest.raises(IndexNotBuiltError):
        search_questions(store, "anything")


def test_failed_rebuild_keeps_existing_store(tmp_path: Path, real_bank: QuestionBank) -> None:
    store = VectorStore(tmp_path, FakeEmbedder(), "bank")
    before = ingest(real_bank, store)

    class BrokenEmbedder(FakeEmbedder):
        def embed(self, texts):  # type: ignore[no-untyped-def]
            raise RuntimeError("model download failed")

    broken = VectorStore(tmp_path, BrokenEmbedder(), "bank")
    with pytest.raises(RuntimeError):
        ingest(real_bank, broken)
    assert store.count() == before  # old store untouched


def test_store_records_bank_fingerprint(tmp_path: Path, real_bank: QuestionBank) -> None:
    store = VectorStore(tmp_path, FakeEmbedder(), "bank")
    ingest(real_bank, store)
    info = store.info()
    assert info["bank_sha256"] == bank_fingerprint(real_bank)
    assert info["embedder"] == FakeEmbedder().name


def test_embedder_mismatch_detected(tmp_path: Path, real_bank: QuestionBank) -> None:
    ingest(real_bank, VectorStore(tmp_path, FakeEmbedder(dim=256), "bank"))
    with pytest.raises(EmbedderMismatchError):
        search_questions(VectorStore(tmp_path, FakeEmbedder(dim=32), "bank"), "python")


# ---- search_questions ---------------------------------------------------------------------


def test_exact_question_text_ranks_first(fake_store: VectorStore) -> None:
    hits = search_questions(fake_store, "What is the difference between INNER JOIN and LEFT JOIN?")
    assert hits[0].qid == "data-sql-001"
    assert hits[0].similarity >= hits[-1].similarity  # best first


def test_results_are_questions_only(fake_store: VectorStore, real_bank: QuestionBank) -> None:
    question_ids = {q.id for q in real_bank.questions}
    hits = search_questions(fake_store, "threads", k=10)
    assert all(h.qid in question_ids for h in hits)
    assert len({h.qid for h in hits}) == len(hits)


def test_hit_contains_question_but_not_reference_answer(
    fake_store: VectorStore, real_bank: QuestionBank
) -> None:
    """The reference answer is embedded for matching but must never be returned."""
    hit = search_questions(fake_store, "INNER JOIN vs LEFT JOIN", k=1)[0]
    source = next(q for q in real_bank.questions if q.id == hit.qid)
    assert hit.question == source.question
    assert source.reference_answer not in hit.question


def test_role_filter(fake_store: VectorStore) -> None:
    hits = search_questions(fake_store, "transformer attention", role="backend", k=10)
    assert hits
    assert all(h.role is Role.BACKEND for h in hits)


def test_difficulty_filter(fake_store: VectorStore) -> None:
    hits = search_questions(fake_store, "sql", role=Role.DATA, difficulty=3, k=20)
    assert hits
    assert all(h.difficulty == 3 and h.role is Role.DATA for h in hits)


def test_exclude_ids_skips_asked_questions(fake_store: VectorStore) -> None:
    query = "What is the difference between INNER JOIN and LEFT JOIN?"
    hits = search_questions(fake_store, query, exclude_ids={"data-sql-001"}, k=10)
    assert "data-sql-001" not in {h.qid for h in hits}


def test_exclusions_can_leave_fewer_than_k(fake_store: VectorStore) -> None:
    all_hard_sql = search_questions(fake_store, "sql", role="data", difficulty=3, k=50)
    asked = {h.qid for h in all_hard_sql[:-1]}
    left = search_questions(fake_store, "sql", role="data", difficulty=3, exclude_ids=asked, k=10)
    assert [h.qid for h in left] == [all_hard_sql[-1].qid]


def test_similarity_in_range(fake_store: VectorStore) -> None:
    for h in search_questions(fake_store, "database index", k=10):
        assert -1.0 <= h.similarity <= 1.0 + 1e-6


def test_k_limits_results(fake_store: VectorStore) -> None:
    assert len(search_questions(fake_store, "python", k=3)) == 3
    with pytest.raises(ValueError):
        search_questions(fake_store, "python", k=0)


def test_blank_query_returns_empty(fake_store: VectorStore) -> None:
    assert search_questions(fake_store, "   ") == []


def test_unknown_role_raises(fake_store: VectorStore) -> None:
    with pytest.raises(ValueError):
        search_questions(fake_store, "x", role="frontend")


# ---- get_rubric ---------------------------------------------------------------------------


def test_get_rubric_returns_items_in_order(
    fake_store: VectorStore, real_bank: QuestionBank
) -> None:
    question = next(q for q in real_bank.questions if len(q.rubric) >= 4)
    rubric = get_rubric(fake_store, question.id)
    assert rubric.qid == question.id
    assert [i.id for i in rubric.items] == [r.id for r in question.rubric]
    assert [i.criterion for i in rubric.items] == [r.criterion for r in question.rubric]
    assert [i.position for i in rubric.items] == list(range(1, len(question.rubric) + 1))
    assert rubric.ids == frozenset(r.id for r in question.rubric)


def test_rubric_ids_belong_only_to_that_question(fake_store: VectorStore) -> None:
    """The grounding check relies on this: another question's rubric id is not allowed."""
    rubric = get_rubric(fake_store, "data-sql-001")
    assert "data-sql-002-r1" not in rubric.ids
    assert "data-sql-001-r1" in rubric.ids


def test_get_rubric_unknown_question(fake_store: VectorStore) -> None:
    with pytest.raises(UnknownQuestionError):
        get_rubric(fake_store, "ml-nope-999")
