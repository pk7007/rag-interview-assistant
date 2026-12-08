"""Retrieval metrics over a hand-written golden set (data/eval/retrieval_golden.json).

For each golden query we search the whole bank (no role filter) and check where the
expected question lands in the ranking:
  recall@1 = share of queries where it is first
  recall@5 = share where it is in the top 5
  MRR      = mean of 1/rank (0 if not in the returned list)
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, TypeAdapter

from app.retrieval.retriever import search_questions
from app.retrieval.store import VectorStore

RANK_DEPTH = 10  # how many questions we retrieve per query when computing MRR


class GoldenItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    query: str
    expected_qid: str


def load_golden(path: Path) -> list[GoldenItem]:
    items = TypeAdapter(list[GoldenItem]).validate_python(
        json.loads(path.read_text(encoding="utf-8"))
    )
    if not items:
        raise ValueError(f"{path}: golden set is empty")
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
    hits_1 = hits_5 = 0
    reciprocal_sum = 0.0
    misses: list[str] = []
    for ranking, gold in zip(rankings, expected, strict=True):
        rank = ranking.index(gold) + 1 if gold in ranking else None
        if rank is not None:
            reciprocal_sum += 1.0 / rank
            hits_1 += rank == 1
            hits_5 += rank <= 5
        if rank is None or rank > 5:
            misses.append(gold)
    n = len(expected)
    return Metrics(n, hits_1 / n, hits_5 / n, reciprocal_sum / n, tuple(misses))


def evaluate(store: VectorStore, golden: Sequence[GoldenItem]) -> Metrics:
    rankings = [[h.qid for h in search_questions(store, g.query, k=RANK_DEPTH)] for g in golden]
    return score_rankings(rankings, [g.expected_qid for g in golden])
