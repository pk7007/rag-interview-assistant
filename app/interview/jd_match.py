"""Which bank questions test each requirement of a job description (JD).

Each bullet of a position's description is one requirement. It is compared with the bank's
questions for the position's role, using the question vectors already in the store (question +
reference answer, the same embedder as retrieval). A question counts for a requirement when the
cosine similarity reaches JD_MATCH_THRESHOLD.

The threshold is provisional: it was set by reading the matches for the dummy positions, not
measured against labels. At 0.30 the core bullet of every position finds a question (for
example "Design and build REST APIs" -> API versioning, 0.33), but some matches are loose
(for example "Choose between classical ML and deep learning" -> SGD vs Adam, 0.31). The panel
always sees which question was matched, and `make jd-requirements` writes every match and near
miss to results/jd_requirements.json so people can check them.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.jobs import Job
from app.retrieval.store import VectorStore

JD_MATCH_THRESHOLD = 0.30


class RequirementMatch(BaseModel):
    """One JD requirement and the bank questions that test it (qid -> similarity)."""

    model_config = ConfigDict(frozen=True)

    requirement: str
    questions: dict[str, float]


def _similarities(store: VectorStore, text: str, role: str) -> dict[str, float]:
    """Similarity of `text` to every question of `role` in the bank."""
    hits = store.query(text, k=max(store.count(), 1), filters={"kind": "question", "role": role})
    return {str(h.metadata["qid"]): round(h.similarity, 4) for h in hits}


def requirement_matches(
    store: VectorStore, job: Job, threshold: float = JD_MATCH_THRESHOLD
) -> list[RequirementMatch]:
    """For each JD bullet, in order, the questions at or above `threshold`."""
    return [
        RequirementMatch(
            requirement=requirement,
            questions={
                qid: sim
                for qid, sim in _similarities(store, requirement, job.role).items()
                if sim >= threshold
            },
        )
        for requirement in job.description
    ]


def closest_questions(
    store: VectorStore, job: Job, top: int = 3
) -> list[tuple[str, list[tuple[str, float]]]]:
    """For each JD bullet, the `top` most similar questions whatever their similarity. Used by
    scripts/jd_requirements.py to show near misses next to the matches."""
    out = []
    for requirement in job.description:
        ranked = sorted(
            _similarities(store, requirement, job.role).items(), key=lambda kv: (-kv[1], kv[0])
        )
        out.append((requirement, ranked[:top]))
    return out
