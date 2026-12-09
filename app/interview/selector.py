"""Choose the next question. Deterministic rules, no LLM.

Why no LLM here: questions always come from the vetted bank, so the model can never invent
a question, and the choice is easy to explain to a panel.

Rules:
  - never repeat a question in a session;
  - prefer the target difficulty, then the nearest one;
  - prefer topics not yet covered;
  - among equal candidates pick at random with the session's seed, so two candidates do not
    get the same sequence but a session can be replayed exactly.
"""

from __future__ import annotations

import random
from collections.abc import Collection

from app.kb.schema import Role
from app.retrieval.retriever import QuestionHit, list_questions
from app.retrieval.store import VectorStore

MIN_DIFFICULTY, MAX_DIFFICULTY = 1, 3


def next_difficulty(current: int, last_score: float | None) -> int:
    """Adapt difficulty: up one after a strong answer (>= 4), down one after a weak one (<= 2).

    `last_score` is None when the last answer had no accepted scores (e.g. sent for human
    review); then difficulty stays the same.
    """
    if last_score is None:
        return current
    if last_score >= 4:
        return min(current + 1, MAX_DIFFICULTY)
    if last_score <= 2:
        return max(current - 1, MIN_DIFFICULTY)
    return current


def _difficulty_order(target: int) -> list[int]:
    """Target first, then nearest: e.g. 2 -> [2, 1, 3]; 1 -> [1, 2, 3]."""
    levels = range(MIN_DIFFICULTY, MAX_DIFFICULTY + 1)
    return sorted(levels, key=lambda d: (abs(d - target), d))


def pick_next_question(
    store: VectorStore,
    role: Role | str,
    target_difficulty: int,
    asked_ids: Collection[str],
    covered_topics: Collection[str],
    rng: random.Random,
) -> QuestionHit | None:
    """The next question, or None if this role has no unasked questions left."""
    for difficulty in _difficulty_order(target_difficulty):
        candidates = list_questions(store, role=role, difficulty=difficulty, exclude_ids=asked_ids)
        if not candidates:
            continue
        candidates.sort(key=lambda c: c.qid)  # same seed -> same pick, whatever the store order
        fresh = [c for c in candidates if c.topic not in covered_topics]
        return rng.choice(fresh or candidates)
    return None
