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

import hashlib
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlmodel import Session, col, select

from app.interview.models import CandidateProfile, InterviewSession, Turn, TurnStatus
from app.retrieval.hybrid import Reranker, hybrid_rank, tokenize
from app.retrieval.store import Record, VectorStore

SNIPPET_CHARS = 280
MAX_RESULTS = 50
# Provisional cutoffs for the default MiniLM models, tuned on synthetic answers.
# One matching word out of two needs vector support. A paraphrase with no other
# matches needs stronger similarity and can only return the closest answer.
MIN_PARTIAL_COSINE = 0.30
MIN_FALLBACK_COSINE = 0.40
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


def _doc_id(turn: Turn) -> str:
    """SQLite can reuse a turn ID after a reset. Bind the vector to its session and text."""
    digest = hashlib.sha256((turn.masked_answer or "").encode("utf-8")).hexdigest()
    return f"{turn.session_id}:{turn.id}:{digest}"


def _sync_index(index: VectorStore, turns: dict[str, Turn]) -> None:
    """Embed the masked answers the index does not hold yet."""
    have = index.ids()
    index.upsert(
        [
            Record(
                id=doc_id,
                text=t.masked_answer or "",
                metadata={"session_id": t.session_id, "turn_id": t.id or 0},
            )
            for doc_id, t in turns.items()
            if doc_id not in have and t.masked_answer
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
    req_ids: set[str] | None = None,
) -> list[AnswerHit]:
    """Answers relevant to `query`, best first, after the optional filters. `req_ids` keeps
    only applications for those positions (the signed-in panelist's assignments)."""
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
    if req_ids is not None:
        statement = statement.where(col(CandidateProfile.req_id).in_(req_ids))
    if needs_review is not None:
        statement = statement.where(col(Turn.needs_human_review) == needs_review)
        if not needs_review:  # "does not need review" is only known once scoring is done
            statement = statement.where(col(Turn.status) != TurnStatus.SCORING.value)
    rows = {_doc_id(t): (t, s, p) for t, s, p in db.exec(statement)}
    if not rows:
        return []

    turns = {doc_id: t for doc_id, (t, _, _) in rows.items()}
    _sync_index(index, turns)
    corpus = {doc_id: t.masked_answer or "" for doc_id, (t, _, _) in rows.items()}
    # Exclude legacy vectors, earlier revisions and SQL-filtered turns before rank fusion.
    vectors = [h for h in index.query(query, k=index.count(), filters={}) if h.id in rows]
    ranked = hybrid_rank(
        query,
        corpus,
        [h.id for h in vectors],
        reranker,
        rerank_top=limit,
        min_rerank_score=MIN_RERANK_SCORE if reranker is not None else None,
        weak_match_ids={h.id for h in vectors if h.similarity >= MIN_PARTIAL_COSINE},
    )
    if (
        not ranked
        and vectors
        and vectors[0].similarity >= MIN_FALLBACK_COSINE
        and len(set(tokenize(query))) >= 2
    ):
        ranked = [vectors[0].id]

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
