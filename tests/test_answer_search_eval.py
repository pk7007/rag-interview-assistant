"""Synthetic answer-search benchmark. Unit tests never load model weights."""

from pathlib import Path

import pytest

from app.retrieval.embedder import FakeEmbedder
from app.retrieval.hybrid import FakeReranker
from app.retrieval.store import VectorStore
from scripts.eval_answer_search import FIXTURE, Benchmark, evaluate, summarize


def test_metrics_include_false_positives_and_partial_recall() -> None:
    rows = [
        {"expected": ["a", "b"], "found": ["c", "a"]},
        {"expected": ["c"], "found": ["c"]},
        {"expected": [], "found": ["a"], "review": False, "outside_filters": ["a"]},
        {"expected": [], "found": []},
    ]
    assert summarize(rows) == {
        "queries": 4,
        "positive_queries": 2,
        "top1_hits": 1,
        "macro_recall_at_5": 0.75,
        "micro_precision_all_results": 0.5,
        "no_match_queries": 2,
        "correctly_empty": 1,
        "filtered_queries": 1,
        "filter_violations": 1,
    }


def test_synthetic_search_runs_with_isolated_index(tmp_path: Path) -> None:
    benchmark = Benchmark.model_validate_json(FIXTURE.read_bytes())
    index = VectorStore(tmp_path, FakeEmbedder(), "answers")
    try:
        report = evaluate(benchmark, index, FakeReranker())
        assert index.count() == len(benchmark.answers)
        assert report["summary"]["filter_violations"] == 0
        assert report["summary"]["no_match_queries"] > 0
        assert report["summary"]["filtered_queries"] > 0
        assert report["summary"]["top1_hits"] > 0
        benchmark.queries[0].expected = ["unknown"]
        with pytest.raises(ValueError, match="Invalid expected"):
            evaluate(benchmark, index, FakeReranker())
    finally:
        index._client.close()
