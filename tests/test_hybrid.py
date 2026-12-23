"""Hybrid search: BM25, rank fusion, reranking, and the search modes. No model downloads:
FakeEmbedder for vectors and FakeReranker for reranking."""

from __future__ import annotations

import pytest

from app.config import get_settings
from app.retrieval.evaluation import evaluate, load_golden
from app.retrieval.hybrid import BM25, FakeReranker, hybrid_rank, rrf_fuse, tokenize
from app.retrieval.retriever import search_questions
from app.retrieval.store import VectorStore

DOCS = {
    "kafka": "Kafka keeps messages in partitions; consumers read by offset.",
    "mvcc": "MVCC lets readers see a snapshot while writers create new row versions.",
    "gil": "The GIL lets one thread run Python bytecode at a time.",
}


def test_tokenize_drops_common_words_and_keeps_terms() -> None:
    assert tokenize("What is the GIL in CPython?") == ["gil", "cpython"]


def test_tokenize_preserves_language_names_without_arbitrary_suffixes() -> None:
    assert tokenize("C/C++17, C#, F#, ASP.NET, foo###") == [
        "c",
        "c++",
        "17",
        "c#",
        "f#",
        "asp",
        ".net",
        "foo",
    ]


def test_tokenize_keeps_non_ascii_words() -> None:
    assert tokenize("Café résumé 数据") == ["café", "résumé", "数据"]


@pytest.mark.parametrize("term", ["C", "C++", "C#", ".NET", "net"])
def test_technical_keywords_only_match_the_right_answer(term: str) -> None:
    docs = {name: f"Experience with {name}." for name in ("C", "C++", "C#", ".NET", "net")}
    assert [key for key, _ in BM25(docs).rank(term)] == [term]


def test_bm25_finds_the_exact_term_and_ignores_unrelated_documents() -> None:
    ranked = BM25(DOCS).rank("how does MVCC work")
    assert [doc_id for doc_id, _ in ranked] == ["mvcc"]


def test_bm25_rare_terms_weigh_more_than_common_ones() -> None:
    docs = {"a": "python python python list", "b": "python generator", "c": "python dict"}
    ranked = BM25(docs).rank("python generator")
    assert ranked[0][0] == "b"


def test_bm25_on_an_empty_corpus_finds_nothing() -> None:
    assert BM25({}).rank("anything") == []


def test_rrf_rewards_agreement_between_rankings() -> None:
    fused = rrf_fuse([["x", "y", "z"], ["y", "x", "w"]])
    assert [doc_id for doc_id, _ in fused][:2] in (["x", "y"], ["y", "x"])
    assert {doc_id for doc_id, _ in fused} == {"x", "y", "z", "w"}
    # an id in both lists beats one that is first in only one list
    fused = rrf_fuse([["solo", "both"], ["both"]])
    assert fused[0][0] == "both"


def test_hybrid_rank_lets_keywords_rescue_a_weak_vector_ranking() -> None:
    # The vector ranking puts "gil" first; the keyword "partitions" only matches "kafka".
    ranked = hybrid_rank("kafka partitions offset", DOCS, vector_ranking=["gil", "mvcc", "kafka"])
    assert ranked[0] == "kafka"


def test_hybrid_rank_ignores_vector_ids_outside_the_corpus() -> None:
    assert "other" not in hybrid_rank("gil", DOCS, vector_ranking=["other", "gil"])


def test_reranker_reorders_only_the_top_results() -> None:
    class Reverse:
        name = "reverse"

        def score(self, query: str, texts: list[str]) -> list[float]:  # type: ignore[override]
            return [float(i) for i in range(len(texts))]  # last one scores highest

    fused = hybrid_rank("python", DOCS, vector_ranking=["kafka", "mvcc", "gil"])
    reranked = hybrid_rank("python", DOCS, ["kafka", "mvcc", "gil"], Reverse(), rerank_top=2)
    assert reranked[:2] == list(reversed(fused[:2]))
    assert reranked[2:] == fused[2:]


def test_fake_reranker_counts_shared_terms() -> None:
    assert FakeReranker().score("kafka offset", [DOCS["kafka"], DOCS["gil"]]) == [2.0, 0.0]


@pytest.mark.parametrize("mode", ["vector", "hybrid", "hybrid_rerank"])
def test_every_mode_finds_a_question_by_its_own_words(fake_store: VectorStore, mode: str) -> None:
    hits = search_questions(
        fake_store,
        "Explain how Python decorators work and give a practical use case.",
        k=3,
        mode=mode,  # type: ignore[arg-type]
        reranker=FakeReranker(),
    )
    assert hits and hits[0].qid == "backend-python-003"


def test_hybrid_modes_respect_the_role_filter_and_exclusions(fake_store: VectorStore) -> None:
    hits = search_questions(
        fake_store,
        "python decorators",
        role="data",
        exclude_ids={"data-sql-001"},
        k=10,
        mode="hybrid",
    )
    assert hits and all(h.role.value == "data" for h in hits)
    assert "data-sql-001" not in {h.qid for h in hits}


def test_hybrid_rerank_needs_a_reranker(fake_store: VectorStore) -> None:
    with pytest.raises(ValueError, match="reranker"):
        search_questions(fake_store, "python", mode="hybrid_rerank")


def test_evaluate_runs_every_mode_on_the_golden_set(fake_store: VectorStore) -> None:
    golden = load_golden(get_settings().golden_path)
    for mode in ("vector", "hybrid", "hybrid_rerank"):
        report = evaluate(fake_store, golden, mode=mode, reranker=FakeReranker())  # type: ignore[arg-type]
        assert report.overall.n == len(golden)
        assert 0.0 <= report.overall.mrr <= 1.0


def test_min_rerank_score_keeps_only_results_the_reranker_judges_relevant() -> None:
    ranked = hybrid_rank(
        "kafka offset", DOCS, ["gil", "mvcc", "kafka"], FakeReranker(), min_rerank_score=0.0
    )
    assert ranked == ["kafka"]  # the others share no term, so their score is 0


def test_min_rerank_score_still_keeps_keyword_matches_the_reranker_scores_low() -> None:
    class Harsh:
        name = "harsh"

        def score(self, query: str, texts: list[str]) -> list[float]:  # type: ignore[override]
            return [-1.0] * len(texts)  # judges everything irrelevant

    ranked = hybrid_rank(
        "partitions", DOCS, ["gil", "mvcc", "kafka"], Harsh(), min_rerank_score=0.0
    )
    assert ranked == ["kafka"]  # contains the search word, so it is kept


def test_one_shared_common_word_is_not_enough_to_be_kept() -> None:
    class Harsh:
        name = "harsh"

        def score(self, query: str, texts: list[str]) -> list[float]:  # type: ignore[override]
            return [-1.0] * len(texts)

    # "gil" shares only "thread" (1 of 3 words); "kafka" has "offset" and "partitions" (2 of 3)
    ranked = hybrid_rank(
        "thread offset partitions", DOCS, ["gil", "mvcc", "kafka"], Harsh(), min_rerank_score=0.0
    )
    assert ranked == ["kafka"]


def test_two_term_query_needs_semantic_support_for_one_word_matches() -> None:
    class LowScores:
        name = "low"

        def score(self, query: str, texts: list[str]) -> list[float]:
            return [-1.0] * len(texts)

    corpus = {"a": "bus route", "b": "bus timetable", "c": "bus ticket"}
    ranked = hybrid_rank(
        "bus route",
        corpus,
        list(corpus),
        LowScores(),
        min_rerank_score=0,
        weak_match_ids={"b"},
    )
    assert set(ranked) == {"a", "b"}
