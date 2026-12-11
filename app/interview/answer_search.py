"""HR answer search: find candidates' answers about a skill or topic, for the panel.

The search is hybrid (BM25 + MiniLM vectors, fused by rank) and the top results are re-ordered
by a cross-encoder; see app/retrieval/hybrid.py. Results are ordered by RELEVANCE TO THE QUERY,
never by AI score: the AI score and review status are shown next to each result, but the app
does not rank candidates (PRODUCT.md principle 2: the human decides).

Privacy: only MASKED answers are indexed and embedded (they were masked before they were
stored). Names and the application form are added to results from the database for the
panel's eyes only; they are never embedded or logged.

The vector index (Chroma collection "answers") is brought up to date at the start of each
search: answers it does not hold yet are embedded then. That keeps submitting an answer fast
and needs no separate indexing job.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlmodel import Session, col, select

from app.interview.models import CandidateProfile, InterviewSession, Turn, TurnStatus
from app.retrieval.hybrid import Reranker, hybrid_rank
from app.retrieval.store import Record, VectorStore

SNIPPET_CHARS = 280
MAX_RESULTS = 50
# An answer is listed if it contains at least half of the search words, or if the cross-encoder
# scores it above 0. That model returns raw logits (checked: about +4 relevant, -11 unrelated),
# so 0 means "more likely relevant than not" (sigmoid 0.5). Anything else is left out rather
# than listed at the bottom, so HR is not shown unrelated answers.
MIN_RERANK_SCORE = 0.0


class AnswerHit(BaseModel):
    """One answer that matches the search, with what the panel needs to decide to open it."""

    model_config = ConfigDict(frozen=True)

    session_id: str
    candidate_name: str | None  # None for sessions started before the candidate portal
    job_title: str | None
    role: str
    position: int
    question: str
    topic: str
    snippet: str  # start of the masked answer
    question_score: float | None  # the AI's suggestion; None if not scored or left to a human
    scoring: bool  # the AI is still scoring this answer
    needs_human_review: bool


def _doc_id(turn_id: int | None) -> str:
    return f"turn-{turn_id}"


def _sync_index(index: VectorStore, turns: list[Turn]) -> None:
    """Embed the masked answers the index does not hold yet."""
    have = index.ids()
    missing = [t for t in turns if _doc_id(t.id) not in have and t.masked_answer]
    index.upsert(
        [
            Record(
                id=_doc_id(t.id),
                text=t.masked_answer or "",
                metadata={"session_id": t.session_id, "turn_id": t.id or 0},
            )
            for t in missing
        ]
    )


def _snippet(text: str) -> str:
    return text if len(text) <= SNIPPET_CHARS else text[:SNIPPET_CHARS].rstrip() + "…"


def search_answers(
    db: Session,
    index: VectorStore,
    query: str,
    reranker: Reranker | None,
    role: str | None = None,
    req_id: str | None = None,
    needs_review: bool | None = None,
    limit: int = MAX_RESULTS,
) -> list[AnswerHit]:
    """Answers relevant to `query`, best first, after the optional filters."""
    if not query.strip():
        return []
    statement: Any = (
        select(Turn, InterviewSession, CandidateProfile)
        .join(InterviewSession, col(Turn.session_id) == col(InterviewSession.id))
        .join(
            CandidateProfile,
            col(CandidateProfile.session_id) == col(Turn.session_id),
            isouter=True,
        )
        .where(col(Turn.masked_answer).is_not(None))
        .where(col(Turn.masked_answer) != "")
    )
    if role is not None:
        statement = statement.where(col(InterviewSession.role) == role)
    if req_id is not None:
        statement = statement.where(col(CandidateProfile.req_id) == req_id)
    if needs_review is not None:
        statement = statement.where(col(Turn.needs_human_review) == needs_review)
        if not needs_review:  # "does not need review" is only known once scoring is done
            statement = statement.where(col(Turn.status) != TurnStatus.SCORING.value)
    rows = {_doc_id(t.id): (t, s, p) for t, s, p in db.exec(statement)}
    if not rows:
        return []

    turns = [t for t, _, _ in rows.values()]
    _sync_index(index, turns)
    corpus = {doc_id: t.masked_answer or "" for doc_id, (t, _, _) in rows.items()}
    vector_ids = [h.id for h in index.query(query, k=index.count(), filters={})]
    ranked = hybrid_rank(
        query,
        corpus,
        vector_ids,
        reranker,
        rerank_top=limit,
        min_rerank_score=MIN_RERANK_SCORE if reranker is not None else None,
    )

    hits = []
    for doc_id in ranked[:limit]:
        turn, session, profile = rows[doc_id]
        hits.append(
            AnswerHit(
                session_id=session.id,
                candidate_name=f"{profile.first_name} {profile.last_name}" if profile else None,
                job_title=profile.job_title if profile else None,
                role=session.role,
                position=turn.position,
                question=turn.question,
                topic=turn.topic,
                snippet=_snippet(turn.masked_answer or ""),
                question_score=turn.question_score,
                scoring=turn.status == TurnStatus.SCORING.value,
                needs_human_review=turn.needs_human_review,
            )
        )
    return hits
