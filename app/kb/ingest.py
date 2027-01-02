"""Turn the question bank into store records and load them into ChromaDB (`make ingest`).

The bank is dummy text we wrote, with no candidate data, so no masking is needed here.
Candidate answers are masked in Phase 2 before they reach any model.
"""

from __future__ import annotations

from app.kb.loader import bank_fingerprint
from app.kb.schema import Question, QuestionBank
from app.retrieval.store import KIND_QUESTION, KIND_RUBRIC, Record, VectorStore


def _metadata(q: Question, kind: str) -> dict[str, str | int]:
    return {
        "qid": q.id,
        "role": q.role.value,
        "topic": q.topic,
        "difficulty": q.difficulty,
        "kind": kind,
    }


def bank_to_records(bank: QuestionBank) -> list[Record]:
    """One record per question plus one per rubric item.

    The question record *embeds* the question plus its reference answer, because a short
    question alone gives the embedder little to match a paraphrased search against. The bare
    question and the reference answer are also kept in metadata: search results return only
    the question, and get_rubric() hands the reference answer to the scorer (never to a
    candidate).
    """
    records: list[Record] = []
    for q in bank.questions:
        records.append(
            Record(
                id=q.id,
                text=f"{q.question}\n{q.reference_answer}",
                metadata=_metadata(q, KIND_QUESTION)
                | {"question": q.question, "reference_answer": q.reference_answer},
            )
        )
        records.extend(
            Record(
                id=r.id,
                text=r.criterion,
                metadata=_metadata(q, KIND_RUBRIC) | {"position": n},
            )
            for n, r in enumerate(q.rubric, start=1)
        )
    return records


def ingest(bank: QuestionBank, store: VectorStore) -> int:
    """Rebuild the store from the bank. Returns the number of records stored."""
    return store.rebuild(bank_to_records(bank), bank_hash=bank_fingerprint(bank))
