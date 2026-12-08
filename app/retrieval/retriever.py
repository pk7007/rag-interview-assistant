"""Public retrieval API used by the interview flow.

- search_questions(): pick the next question to ask (filtered by role/difficulty, skipping
  ones already asked).
- get_rubric(): fetch the rubric items for one question, with ids, for scoring + grounding.
"""

from __future__ import annotations

from collections.abc import Collection

from pydantic import BaseModel, ConfigDict

from app.errors import UnknownQuestionError
from app.kb.schema import Role
from app.retrieval.store import KIND_QUESTION, KIND_RUBRIC, VectorStore


class QuestionHit(BaseModel):
    model_config = ConfigDict(frozen=True)

    qid: str
    role: Role
    topic: str
    difficulty: int
    text: str
    similarity: float


class RetrievedRubricItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    qid: str
    criterion: str


def search_questions(
    store: VectorStore,
    query: str,
    role: Role | str | None = None,
    difficulty: int | None = None,
    exclude_ids: Collection[str] = (),
    k: int = 5,
) -> list[QuestionHit]:
    """Questions most similar to `query`, best first."""
    if k <= 0:
        raise ValueError("k must be positive")
    if not query.strip():
        return []
    filters = {
        "kind": KIND_QUESTION,
        "role": Role(role).value if role is not None else None,
        "difficulty": difficulty,
        "qid": {"$nin": sorted(exclude_ids)} if exclude_ids else None,
    }
    return [
        QuestionHit(
            qid=h.metadata["qid"],
            role=Role(h.metadata["role"]),
            topic=h.metadata["topic"],
            difficulty=h.metadata["difficulty"],
            text=h.text,
            similarity=h.similarity,
        )
        for h in store.query(query, k=k, filters=filters)
    ]


def _rubric_number(rubric_id: str) -> int:
    return int(rubric_id.rsplit("-r", 1)[1])


def get_rubric(store: VectorStore, qid: str) -> list[RetrievedRubricItem]:
    """All rubric items for `qid`, in rubric order (r1, r2, ...)."""
    hits = store.get({"qid": qid, "kind": KIND_RUBRIC})
    if not hits:
        raise UnknownQuestionError(f"no rubric found for question {qid!r}")
    items = [RetrievedRubricItem(id=h.id, qid=qid, criterion=h.text) for h in hits]
    return sorted(items, key=lambda r: _rubric_number(r.id))
