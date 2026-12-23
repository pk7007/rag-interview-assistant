"""Hybrid search: keyword (BM25) + vector (MiniLM) rankings, fused, then optionally reranked.

Why hybrid: vectors find answers that mean the same thing in other words; BM25 finds exact
terms (a tool name such as "Kafka", an acronym such as "MVCC") that a small embedding model
can blur. Neither score is on the same scale, so we fuse the two RANKINGS, not the scores, with
Reciprocal Rank Fusion: score(d) = sum over rankings of 1 / (RRF_K + rank of d).

Why rerank: a cross-encoder reads the query and one text together, which judges relevance
better than comparing two separate vectors, but it is slower. So it only re-orders the top
RERANK_TOP of the fused list.

Plain Python on purpose (no extra library): BM25 is a short formula and the corpus is small.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

RRF_K = 60  # the usual constant from the RRF paper; damps the effect of the very top ranks
RERANK_TOP = 20  # how many fused results the cross-encoder re-orders

# Preserve technical names before splitting ordinary punctuation. Allow C++17, ASP.NET etc.
# \w is Unicode in Python, so "café" or "数据" stay whole words instead of being dropped.
_TOKEN_RE = re.compile(r"c\+\+(?!\+)|[cf]#(?!#)|\.net\b|\w+")
# Very common words carry no meaning for search; dropping them keeps BM25 focused on terms.
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "how",
        "i",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "their",
        "them",
        "this",
        "to",
        "use",
        "used",
        "using",
        "what",
        "when",
        "where",
        "which",
        "why",
        "with",
        "you",
        "your",
    }
)


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS]


class BM25:
    """Okapi BM25 over a fixed set of documents (k1 = 1.5, b = 0.75, the usual defaults)."""

    def __init__(self, docs: Mapping[str, str], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self._terms = {doc_id: Counter(tokenize(text)) for doc_id, text in docs.items()}
        self._lengths = {doc_id: sum(c.values()) for doc_id, c in self._terms.items()}
        n = len(docs)
        self._avg_len = (sum(self._lengths.values()) / n) if n else 0.0
        df: Counter[str] = Counter()
        for counts in self._terms.values():
            df.update(counts.keys())
        # +1 inside the log keeps the weight positive even for a term in most documents
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def rank(self, query: str) -> list[tuple[str, float]]:
        """Documents that share at least one term with the query, best first (ties by id)."""
        terms = set(tokenize(query))
        scores: dict[str, float] = {}
        for doc_id, counts in self._terms.items():
            norm = self.k1 * (1 - self.b + self.b * self._lengths[doc_id] / (self._avg_len or 1))
            score = sum(
                self._idf[t] * counts[t] * (self.k1 + 1) / (counts[t] + norm)
                for t in terms
                if t in counts
            )
            if score > 0:
                scores[doc_id] = score
        return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def rrf_fuse(rankings: Sequence[Sequence[str]], k: int = RRF_K) -> list[tuple[str, float]]:
    """Reciprocal Rank Fusion of several id rankings, best first (ties by id)."""
    fused: dict[str, float] = {}
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, start=1):
            fused[doc_id] = fused.get(doc_id, 0.0) + 1.0 / (k + rank)
    return sorted(fused.items(), key=lambda item: (-item[1], item[0]))


class Reranker(Protocol):
    name: str

    def score(self, query: str, texts: Sequence[str]) -> list[float]: ...


class FakeReranker:
    """Counts query terms found in each text. Deterministic, no model. For tests only."""

    name = "fake-term-overlap"

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        terms = set(tokenize(query))
        return [float(len(terms & set(tokenize(t)))) for t in texts]


class CrossEncoderReranker:
    """sentence-transformers CrossEncoder (ms-marco-MiniLM-L6-v2 by default). Loads on first use."""

    def __init__(self, model_name: str) -> None:
        self.name = model_name
        self._model: Any = None

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []
        if self._model is None:
            from sentence_transformers import CrossEncoder  # heavy import, only when needed

            self._model = CrossEncoder(self.name)
        scores = self._model.predict([(query, text) for text in texts])
        return [float(s) for s in scores]


def _covers_half(query: str, doc: str) -> bool:
    """True if the document contains at least half of the query's distinct search words."""
    terms = set(tokenize(query))
    found = terms & set(tokenize(doc))
    return 2 * len(found) >= len(terms) > 0


def hybrid_rank(
    query: str,
    corpus: Mapping[str, str],
    vector_ranking: Sequence[str],
    reranker: Reranker | None = None,
    rerank_top: int = RERANK_TOP,
    min_rerank_score: float | None = None,
    weak_match_ids: set[str] | None = None,
) -> list[str]:
    """Ids from `corpus`, best first: BM25 and the vector ranking fused by RRF, then the top
    `rerank_top` re-ordered by `reranker` (if given). Vector ids outside the corpus (e.g.
    filtered out) are ignored.

    With `min_rerank_score`, a result is kept only if the reranker scores it above that OR it
    contains at least half of the search words, so a search returns what is relevant instead
    of every document in some order. The keyword rule matters for short searches such as
    "reference counting", which a question-trained cross-encoder tends to score low; "half"
    stops one common word ("experience") from letting everything through.
    If weak_match_ids is supplied, a single shared word in a two-word query needs
    corroboration from this set (or a positive reranker score)."""
    vector_ids = [doc_id for doc_id in vector_ranking if doc_id in corpus]
    keyword_ids = [doc_id for doc_id, _ in BM25(corpus).rank(query)]
    keyword_set = {d for d in keyword_ids if _covers_half(query, corpus[d])}
    if weak_match_ids is not None and len(terms := set(tokenize(query))) == 2:
        keyword_set = {
            d for d in keyword_set if d in weak_match_ids or terms.issubset(tokenize(corpus[d]))
        }
    fused = [doc_id for doc_id, _ in rrf_fuse([vector_ids, keyword_ids])]
    if reranker is None or not fused:
        return fused
    head, tail = fused[:rerank_top], fused[rerank_top:]
    scores = reranker.score(query, [corpus[doc_id] for doc_id in head])
    # stable: equal rerank scores keep their fused order
    order = sorted(range(len(head)), key=lambda i: (-scores[i], i))
    if min_rerank_score is not None:
        kept = [head[i] for i in order if scores[i] > min_rerank_score or head[i] in keyword_set]
        return kept + [doc_id for doc_id in tail if doc_id in keyword_set]
    return [head[i] for i in order] + tail
