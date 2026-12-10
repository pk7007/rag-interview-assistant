"""Public retrieval API: the interview flow and the retrieval eval.

- list_questions(): the live interview's selector uses this metadata filter (role, difficulty,
  not asked before) to choose the next question by rule.
- search_questions(): semantic search over the bank, measured by `make eval`; the live flow does
  not use it. Returns only the question text, never the reference answer.
- get_rubric(): fetch one question's rubric. The returned RetrievedRubric is the "retrieved
  set" that the Phase 2 grounding check validates scores against.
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
    question: str
    similarity: float | None  # None when listed by filter rather than searched


class _QuestionMeta(BaseModel):
    """Validates the metadata Chroma hands back, so a bad record fails loudly here."""

    qid: str
    role: Role
    topic: str
    difficulty: int
    question: str


class _RubricMeta(BaseModel):
    qid: str
    position: int


class RetrievedRubricItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    qid: str
    position: int
    criterion: str


class RetrievedRubric(BaseModel):
    """The rubric shown to the scorer for one question. Immutable on purpose."""

    model_config = ConfigDict(frozen=True)

    qid: str
    items: tuple[RetrievedRubricItem, ...]

    @property
    def ids(self) -> frozenset[str]:
        """Rubric ids a score may cite. Anything else fails the grounding check."""
        return frozenset(item.id for item in self.items)


def search_questions(
    store: VectorStore,
    query: str,
    role: Role | str | None = None,
    difficulty: int | None = None,
    exclude_ids: Collection[str] = (),
    k: int = 5,
) -> list[QuestionHit]:
    """Questions most similar to `query`, best first. Raises ValueError for a bad role/k."""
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
    hits = []
    for h in store.query(query, k=k, filters=filters):
        meta = _QuestionMeta.model_validate(h.metadata)
        hits.append(
            QuestionHit(
                qid=meta.qid,
                role=meta.role,
                topic=meta.topic,
                difficulty=meta.difficulty,
                question=meta.question,
                similarity=h.similarity,
            )
        )
    return hits


def _role_filter(role: Role | str | None) -> str | None:
    return Role(role).value if role is not None else None


def list_questions(
    store: VectorStore,
    role: Role | str | None = None,
    difficulty: int | None = None,
    exclude_ids: Collection[str] = (),
) -> list[QuestionHit]:
    """All questions matching the filters, sorted by id (no ranking, no query text)."""
    filters = {
        "kind": KIND_QUESTION,
        "role": _role_filter(role),
        "difficulty": difficulty,
        "qid": {"$nin": sorted(exclude_ids)} if exclude_ids else None,
    }
    hits = []
    for record in store.get(filters):
        meta = _QuestionMeta.model_validate(record.metadata)
        hits.append(
            QuestionHit(
                qid=meta.qid,
                role=meta.role,
                topic=meta.topic,
                difficulty=meta.difficulty,
                question=meta.question,
                similarity=None,
            )
        )
    return hits


def get_rubric(store: VectorStore, qid: str) -> RetrievedRubric:
    """The rubric for `qid`, in rubric order (r1, r2, ...)."""
    records = store.get({"qid": qid, "kind": KIND_RUBRIC})
    if not records:
        raise UnknownQuestionError(f"no rubric found for question {qid!r}")
    items = []
    for r in records:
        meta = _RubricMeta.model_validate(r.metadata)
        items.append(
            RetrievedRubricItem(id=r.id, qid=meta.qid, position=meta.position, criterion=r.text)
        )
    items.sort(key=lambda item: item.position)
    return RetrievedRubric(qid=qid, items=tuple(items))
