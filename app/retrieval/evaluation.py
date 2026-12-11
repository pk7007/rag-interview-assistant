"""Retrieval metrics over a hand-written golden set (data/eval/retrieval_golden.json).

For each golden query we search the whole bank (no role filter) and check where the
expected question lands in the ranking:
  recall@1 = share of queries where it is first
  recall@5 = share where it is in the top TOP_K (5)
  MRR      = mean of 1/rank (0 if not in the top RANK_DEPTH)
Results are also broken down per role, so a weak role is not hidden by the average.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from app.errors import GoldenSetError
from app.retrieval.hybrid import Reranker
from app.retrieval.retriever import SearchMode, search_questions
from app.retrieval.store import VectorStore

TOP_K = 5
RANK_DEPTH = 10  # questions retrieved per query when computing MRR


class GoldenItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    query: str
    expected_qid: str

    @property
    def role(self) -> str:
        return self.expected_qid.split("-", 1)[0]


def load_golden(path: Path) -> list[GoldenItem]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        items = TypeAdapter(list[GoldenItem]).validate_python(raw)
    except FileNotFoundError as exc:
        raise GoldenSetError(f"golden set not found: {path}") from exc
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
        raise GoldenSetError(f"{path}: {exc}") from exc
    if not items:
        raise GoldenSetError(f"{path}: golden set is empty")
    return items


@dataclass(frozen=True)
class Metrics:
    n: int
    recall_at_1: float
    recall_at_5: float
    mrr: float
    misses_at_5: tuple[str, ...]


def score_rankings(rankings: Sequence[Sequence[str]], expected: Sequence[str]) -> Metrics:
    if not expected or len(rankings) != len(expected):
        raise ValueError("rankings and expected must be non-empty and the same length")
    hits_1 = hits_k = 0
    reciprocal_sum = 0.0
    misses: list[str] = []
    for ranking, gold in zip(rankings, expected, strict=True):
        rank = ranking.index(gold) + 1 if gold in ranking else None
        if rank is not None:
            reciprocal_sum += 1.0 / rank
            hits_1 += rank == 1
            hits_k += rank <= TOP_K
        if rank is None or rank > TOP_K:
            misses.append(gold)
    n = len(expected)
    return Metrics(n, hits_1 / n, hits_k / n, reciprocal_sum / n, tuple(misses))


@dataclass(frozen=True)
class EvalReport:
    overall: Metrics
    by_role: dict[str, Metrics]


def evaluate(
    store: VectorStore,
    golden: Sequence[GoldenItem],
    mode: SearchMode = "vector",
    reranker: Reranker | None = None,
) -> EvalReport:
    rankings = [
        [
            h.qid
            for h in search_questions(store, g.query, k=RANK_DEPTH, mode=mode, reranker=reranker)
        ]
        for g in golden
    ]
    expected = [g.expected_qid for g in golden]
    by_role: dict[str, Metrics] = {}
    for role in sorted({g.role for g in golden}):
        idx = [i for i, g in enumerate(golden) if g.role == role]
        by_role[role] = score_rankings([rankings[i] for i in idx], [expected[i] for i in idx])
    return EvalReport(overall=score_rankings(rankings, expected), by_role=by_role)
