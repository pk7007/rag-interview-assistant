"""JD requirement -> bank question matching (app/interview/jd_match.py). No real model."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.interview.jd_match import (
    JD_MATCH_THRESHOLD,
    closest_questions,
    requirement_matches,
)
from app.retrieval.store import StoreHit, VectorStore
from tests.test_api import TEST_JOBS

JOB = TEST_JOBS.jobs[0].model_copy(update={"description": ("Write SQL", "Lead a team")})


class StubStore:
    """Answers every query with fixed similarities per requirement text."""

    def __init__(self, table: dict[str, dict[str, float]]) -> None:
        self.table = table
        self.calls: list[Mapping[str, Any]] = []

    def count(self) -> int:
        return 10

    def query(self, text: str, k: int, filters: Mapping[str, Any]) -> list[StoreHit]:
        self.calls.append(filters)
        return [
            StoreHit(id=qid, text="", metadata={"qid": qid}, similarity=sim)
            for qid, sim in self.table.get(text, {}).items()
        ]


TABLE = {
    "Write SQL": {"data-sql-001": 0.62, "data-sql-002": 0.30, "data-etl-001": 0.29},
    "Lead a team": {"data-etl-001": 0.12},
}


def test_questions_at_or_above_the_threshold_match_in_bullet_order() -> None:
    store = StubStore(TABLE)
    matches = requirement_matches(store, JOB)  # type: ignore[arg-type]
    assert [m.requirement for m in matches] == ["Write SQL", "Lead a team"]
    assert matches[0].questions == {"data-sql-001": 0.62, "data-sql-002": 0.30}  # 0.29 is out
    assert matches[1].questions == {}  # a bullet no question tests
    assert all(f == {"kind": "question", "role": JOB.role} for f in store.calls)


def test_threshold_is_the_provisional_value_and_can_be_changed() -> None:
    assert JD_MATCH_THRESHOLD == 0.30
    strict = requirement_matches(StubStore(TABLE), JOB, threshold=0.5)  # type: ignore[arg-type]
    assert strict[0].questions == {"data-sql-001": 0.62}


def test_matches_are_cached_per_store_and_position() -> None:
    store = StubStore(TABLE)
    first = requirement_matches(store, JOB)  # type: ignore[arg-type]
    asked = len(store.calls)
    assert requirement_matches(store, JOB) == first  # type: ignore[arg-type]
    assert len(store.calls) == asked  # the second call asked the store nothing
    rebuilt = StubStore(TABLE)  # a rebuilt index is a new store object: asked again
    requirement_matches(rebuilt, JOB)  # type: ignore[arg-type]
    assert len(rebuilt.calls) == asked


def test_closest_questions_show_near_misses_best_first() -> None:
    near = closest_questions(StubStore(TABLE), JOB, top=2)  # type: ignore[arg-type]
    assert near == [
        ("Write SQL", [("data-sql-001", 0.62), ("data-sql-002", 0.30)]),
        ("Lead a team", [("data-etl-001", 0.12)]),
    ]


def test_real_bank_matches_only_questions_of_the_positions_role(fake_store: VectorStore) -> None:
    near = closest_questions(fake_store, JOB, top=50)
    qids = [qid for _, ranked in near for qid, _ in ranked]
    assert qids and all(qid.startswith(f"{JOB.role.value}-") for qid in qids)
