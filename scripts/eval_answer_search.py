"""Run python -m scripts.eval_answer_search with cached models and synthetic data only."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from typing import Any

from pydantic import BaseModel, Field
from sqlmodel import Session, SQLModel, create_engine

from app.config import PROJECT_ROOT, get_settings
from app.interview.answer_search import search_answers
from app.interview.models import CandidateProfile, InterviewSession, Turn, TurnStatus
from app.kb.schema import Role
from app.provenance import git_commit
from app.retrieval.embedder import SentenceTransformerEmbedder
from app.retrieval.hybrid import CrossEncoderReranker, Reranker
from app.retrieval.store import VectorStore

FIXTURE = PROJECT_ROOT / "data/eval/answer_search.json"


class Answer(BaseModel, extra="forbid"):
    id: str
    role: Role
    req_id: str
    review: bool = False
    text: str = Field(min_length=1)


class Query(BaseModel, extra="forbid"):
    query: str = Field(min_length=1)
    expected: list[str]
    role: Role | None = None
    req_id: str | None = None
    review: bool | None = None

    def allows(self, a: Answer) -> bool:
        return (
            (self.role is None or a.role == self.role)
            and (self.req_id is None or a.req_id == self.req_id)
            and (self.review is None or a.review == self.review)
        )


class Benchmark(BaseModel, extra="forbid"):
    answers: list[Answer] = Field(min_length=1)
    queries: list[Query] = Field(min_length=1)


def seed(db: Session, answers: list[Answer]) -> None:
    for a in answers:
        db.add(
            InterviewSession(
                id=a.id,
                role=a.role.value,
                num_questions=1,
                current_difficulty=2,
                seed=1,
                status="completed",
            )
        )
        db.add(
            CandidateProfile(
                session_id=a.id,
                req_id=a.req_id,
                job_title=a.role.value,
                first_name="Dummy",
                last_name=a.id,
                email="demo@example.invalid",
                phone="0000000000",
                experience="1-3 years",
                message="demo",
            )
        )
        db.add(
            Turn(
                session_id=a.id,
                position=1,
                qid=a.id,
                question="Explain your approach.",
                topic=a.id,
                difficulty=2,
                status=TurnStatus.ANSWERED.value,
                masked_answer=a.text,
                needs_human_review=a.review,
            )
        )
    db.commit()


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    positive = [r for r in rows if r["expected"]]
    negative = [r for r in rows if not r["expected"]]
    filtered = [r for r in rows if {"role", "req_id", "review"} & r.keys()]
    returned = sum(len(r["found"]) for r in rows)
    correct = sum(len(set(r["found"]) & set(r["expected"])) for r in rows)
    return {
        "queries": len(rows),
        "positive_queries": len(positive),
        "top1_hits": sum(bool(set(r["found"][:1]) & set(r["expected"])) for r in positive),
        "macro_recall_at_5": mean(
            len(set(r["found"][:5]) & set(r["expected"])) / len(r["expected"]) for r in positive
        )
        if positive
        else None,
        "micro_precision_all_results": correct / returned if returned else None,
        "no_match_queries": len(negative),
        "correctly_empty": sum(not r["found"] for r in negative),
        "filtered_queries": len(filtered),
        "filter_violations": sum(len(r["outside_filters"]) for r in filtered),
    }


def evaluate(benchmark: Benchmark, index: VectorStore, reranker: Reranker) -> dict[str, Any]:
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    rows = []
    with ExitStack() as stack:
        stack.callback(engine.dispose)
        db = stack.enter_context(Session(engine))
        seed(db, benchmark.answers)
        for q in benchmark.queries:
            allowed = {a.id for a in benchmark.answers if q.allows(a)}
            if set(q.expected) - allowed or len(set(q.expected)) != len(q.expected):
                raise ValueError(f"Invalid expected IDs for {q.query!r}")
            hits = search_answers(
                db, index, q.query, reranker, role=q.role, req_id=q.req_id, needs_review=q.review
            )
            found = [hit.session_id for hit in hits]
            rows.append(
                q.model_dump(mode="json", exclude_none=True)
                | {"found": found, "outside_filters": sorted(set(found) - allowed)}
            )
    return {"summary": summarize(rows), "cases": rows}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--holdout", action="store_true", help="Use the separate validation set")
    holdout = parser.parse_args().holdout
    os.environ["HF_HUB_OFFLINE"] = "1"
    settings = get_settings()
    fixture = FIXTURE.with_name("answer_search_holdout.json") if holdout else FIXTURE
    raw = fixture.read_bytes()
    benchmark = Benchmark.model_validate_json(raw)
    with TemporaryDirectory() as tmp:
        index = VectorStore(Path(tmp), SentenceTransformerEmbedder(settings.embed_model), "answers")
        try:
            result = evaluate(benchmark, index, CrossEncoderReranker(settings.rerank_model))
        finally:
            index._client.close()  # release Chroma file handles before Windows removes the folder
    report = {
        "script": "scripts/eval_answer_search.py",
        "generated_at": datetime.now(UTC).isoformat(),
        "git_commit": git_commit(),
        "working_tree_sha256": {
            name: hashlib.sha256((PROJECT_ROOT / name).read_bytes()).hexdigest()
            for name in (
                "scripts/eval_answer_search.py",
                "app/interview/answer_search.py",
                "app/retrieval/hybrid.py",
            )
        },
        "fixture": fixture.name,
        "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "answers": len(benchmark.answers),
        "embedder": settings.embed_model,
        "reranker": settings.rerank_model,
        "limitations": [
            "Separate synthetic validation set. Keep it out of threshold tuning."
            if holdout
            else "Tuning set for answer-search thresholds. Improvements need held-out validation.",
            "Small synthetic set with author-assigned relevance, one answer per session.",
            "Repeated filter queries are correlated. No independent panel labels.",
            "Measures search_answers only. Excludes HTTP, masking, scoring and production load.",
        ],
        **result,
    }
    settings.results_dir.mkdir(exist_ok=True)
    output = settings.results_dir / fixture.name
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
