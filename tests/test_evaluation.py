"""Retrieval metrics, checked against hand-computed values, and the golden set's integrity."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.config import get_settings
from app.errors import GoldenSetError
from app.kb.schema import QuestionBank
from app.retrieval.evaluation import evaluate, load_golden, score_rankings
from app.retrieval.store import VectorStore


def test_score_rankings_hand_computed() -> None:
    rankings = [
        ["x", "b", "c"],  # gold x at rank 1
        ["a", "b", "y"],  # gold y at rank 3
        ["a", "b", "c", "d", "e", "z"],  # gold z at rank 6: miss @5, RR = 1/6
        ["a"],  # gold w absent: RR = 0
    ]
    m = score_rankings(rankings, ["x", "y", "z", "w"])
    assert m.n == 4
    assert m.recall_at_1 == pytest.approx(1 / 4)
    assert m.recall_at_5 == pytest.approx(2 / 4)
    assert m.mrr == pytest.approx((1 + 1 / 3 + 1 / 6 + 0) / 4)
    assert m.misses_at_5 == ("z", "w")


def test_score_rankings_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        score_rankings([["a"]], ["a", "b"])
    with pytest.raises(ValueError):
        score_rankings([], [])


def test_golden_set_points_at_real_questions(real_bank: QuestionBank) -> None:
    golden = load_golden(get_settings().golden_path)
    ids = {q.id for q in real_bank.questions}
    assert len(golden) >= 40
    assert [g.expected_qid for g in golden if g.expected_qid not in ids] == []
    assert len({g.query for g in golden}) == len(golden)


def test_golden_queries_do_not_copy_question_text(real_bank: QuestionBank) -> None:
    """Paraphrases only: a golden query must not be the question text itself."""
    questions = {q.question.lower().strip() for q in real_bank.questions}
    golden = load_golden(get_settings().golden_path)
    assert [g.query for g in golden if g.query.lower().strip() in questions] == []


def test_evaluate_runs_end_to_end(fake_store: VectorStore) -> None:
    golden = load_golden(get_settings().golden_path)
    report = evaluate(fake_store, golden)
    assert report.overall.n == len(golden)
    assert 0.0 <= report.overall.recall_at_1 <= report.overall.recall_at_5 <= 1.0
    assert set(report.by_role) == {"backend", "data", "ml"}
    assert sum(m.n for m in report.by_role.values()) == len(golden)


@pytest.mark.parametrize(
    ("content", "match"),
    [
        (None, "not found"),
        ("{oops", "golden"),
        (json.dumps([{"query": "x"}]), "golden"),
        ("[]", "empty"),
    ],
)
def test_bad_golden_set_raises_clear_error(tmp_path: Path, content: str | None, match: str) -> None:
    path = tmp_path / "golden.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    with pytest.raises(GoldenSetError, match=match):
        load_golden(path)
