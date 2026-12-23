"""HR answer search: relevance order (never AI-score order), filters, masked-only index, and the
signed-in route. FakeEmbedder, FakeReranker and FakeLLMClient only."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api import app
from app.deps import get_answer_index, get_reranker
from app.interview.answer_search import search_answers
from app.interview.models import CandidateProfile, Turn
from app.interview.service import InterviewService
from app.kb.schema import Role
from app.llm.client import FakeLLMClient
from app.masking import Masker
from app.retrieval.embedder import FakeEmbedder
from app.retrieval.hybrid import FakeReranker
from app.retrieval.store import VectorStore
from tests.conftest import grounded_reply
from tests.test_api import client, panel  # noqa: F401  (pytest fixtures)

KAFKA = "Priya Raman here. Kafka keeps messages in partitions and consumers track offsets."
JOINS = "A left join keeps every row from the left table and fills missing values with null."


@pytest.fixture
def index(tmp_path: Path) -> VectorStore:
    return VectorStore(tmp_path / "answers", FakeEmbedder(), "answers")


def _interview(
    db: Session, store: VectorStore, masker: Masker, role: Role, answer: str, score: int
) -> str:
    """One session with one answered question, scored `score` by the fake model."""
    service = InterviewService(db, store, masker, FakeLLMClient([grounded_reply(score)]))
    session = service.start_session(
        role,
        num_questions=2,
        profile=CandidateProfile(
            session_id="",
            req_id="REQ-1003",
            job_title=f"{role.value} engineer",
            first_name="Dummy",
            last_name=role.value.title(),
            email="dummy@example.com",
            phone="+91 90000 00000",
            experience="1-3 years",
            message="dummy",
        ),
    )
    turn = service.next_question(session.id)
    assert turn is not None
    service.submit_answer(session.id, turn.qid, answer)
    return session.id


def test_results_follow_relevance_not_the_ai_score(
    db: Session, fake_store: VectorStore, masker: Masker, index: VectorStore
) -> None:
    kafka = _interview(db, fake_store, masker, Role.BACKEND, KAFKA, score=1)
    _interview(db, fake_store, masker, Role.DATA, JOINS, score=5)
    hits = search_answers(db, index, "kafka partitions offsets", FakeReranker())
    assert hits[0].session_id == kafka  # most relevant first, though its AI score is lower
    assert hits[0].question_score == 1
    assert hits[0].candidate_name == "Dummy Backend"


def test_unrelated_answers_are_left_out(
    db: Session, fake_store: VectorStore, masker: Masker, index: VectorStore
) -> None:
    kafka = _interview(db, fake_store, masker, Role.BACKEND, KAFKA, score=3)
    _interview(db, fake_store, masker, Role.DATA, JOINS, score=4)
    hits = search_answers(db, index, "kafka partitions", FakeReranker())
    assert [h.session_id for h in hits] == [kafka]


def test_only_masked_answers_are_indexed(
    db: Session, fake_store: VectorStore, masker: Masker, index: VectorStore
) -> None:
    _interview(db, fake_store, masker, Role.BACKEND, KAFKA, score=3)
    hits = search_answers(db, index, "kafka", FakeReranker())
    assert "Priya" not in hits[0].snippet and "<PERSON_1>" in hits[0].snippet
    stored = index.get({})
    assert stored and all("Priya" not in r.text for r in stored)
    assert all("Dummy" not in r.text for r in stored)  # names from the form are never embedded


def test_filters_by_role_and_review_status(
    db: Session, fake_store: VectorStore, masker: Masker, index: VectorStore
) -> None:
    _interview(db, fake_store, masker, Role.BACKEND, KAFKA, score=3)
    data = _interview(db, fake_store, masker, Role.DATA, JOINS, score=4)
    hits = search_answers(db, index, "kafka join", FakeReranker(), role="data")
    assert [h.session_id for h in hits] == [data]
    assert search_answers(db, index, "kafka join", FakeReranker(), needs_review=True) == []


def test_the_index_is_filled_once_and_then_reused(
    db: Session, fake_store: VectorStore, masker: Masker, index: VectorStore
) -> None:
    _interview(db, fake_store, masker, Role.BACKEND, KAFKA, score=3)
    search_answers(db, index, "kafka", None)
    with patch.object(index.embedder, "embed", wraps=index.embedder.embed) as embed:
        search_answers(db, index, "offsets", None)
        embed.assert_called_once_with(["offsets"])
    assert index.count() == 1


def test_answer_change_replaces_the_searchable_vector(
    db: Session, fake_store: VectorStore, masker: Masker, index: VectorStore
) -> None:
    _interview(db, fake_store, masker, Role.BACKEND, KAFKA, score=3)
    search_answers(db, index, "kafka", None)
    turn = db.exec(select(Turn)).one()
    turn.masked_answer = JOINS
    db.commit()
    hits = search_answers(db, index, "join", FakeReranker())
    assert [hit.snippet for hit in hits] == [JOINS]
    assert JOINS in {record.text for record in index.get({})}
    assert search_answers(db, index, "kafka", FakeReranker()) == []


def test_blank_query_or_no_answers_finds_nothing(db: Session, index: VectorStore) -> None:
    assert search_answers(db, index, "   ", None) == []
    assert search_answers(db, index, "kafka", None) == []


@pytest.fixture
def search_client(client: TestClient, index: VectorStore) -> Iterator[TestClient]:  # noqa: F811
    app.dependency_overrides[get_answer_index] = lambda: index
    app.dependency_overrides[get_reranker] = FakeReranker
    yield client


def test_search_route_needs_a_sign_in(search_client: TestClient) -> None:
    assert search_client.post("/search/answers", json={"q": "kafka"}).status_code == 401


def test_search_route_returns_relevant_answers(
    search_client: TestClient,
    panel: dict[str, str],  # noqa: F811
) -> None:
    sid = search_client.post(
        "/sessions",
        data={
            "application": (
                '{"req_id": "REQ-0002", "candidate": {"first_name": "Dummyfirst", '
                '"last_name": "Dummylast", "email": "dummy@example.com", '
                '"phone": "+91 90000 00000", "experience": "1-3 years", "message": "x"}}'
            )
        },
        files={"cv": ("cv.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
    ).json()["session_id"]
    qid = search_client.get(f"/sessions/{sid}/next").json()["question"]["qid"]
    search_client.post(f"/sessions/{sid}/answers", json={"qid": qid, "answer": JOINS})

    r = search_client.post("/search/answers", json={"q": "left join null"}, headers=panel)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    hits = r.json()
    assert hits[0]["session_id"] == sid and hits[0]["candidate_name"] == "Dummyfirst Dummylast"
    assert set(hits[0]) >= {"question_score", "scoring", "needs_human_review", "snippet"}


@pytest.mark.parametrize(
    "params",
    [
        {"q": ""},
        {"q": "   "},
        {"q": "x" * 201},
        {"q": "kafka", "role": "chef"},
        {"q": "kafka", "sort": "score"},
    ],
)
def test_search_route_rejects_bad_input(
    search_client: TestClient,
    panel: dict[str, str],  # noqa: F811
    params: dict[str, str],
) -> None:
    assert search_client.post("/search/answers", json=params, headers=panel).status_code == 422


def test_does_not_need_review_leaves_out_answers_still_being_scored(
    db: Session, fake_store: VectorStore, masker: Masker, index: VectorStore
) -> None:
    queued: list[int] = []
    service = InterviewService(db, fake_store, masker, FakeLLMClient([]), schedule=queued.append)
    session = service.start_session(Role.BACKEND, num_questions=1)
    turn = service.next_question(session.id)
    assert turn is not None
    service.submit_answer(session.id, turn.qid, KAFKA)  # queued, not scored yet
    assert search_answers(db, index, "kafka", FakeReranker(), needs_review=False) == []
    assert search_answers(db, index, "kafka", FakeReranker())[0].scoring


@pytest.mark.parametrize(
    ("query", "similarity", "expected"),
    [("message retention", 0.40, 1), ("message retention", 0.39, 0), ("retention", 0.60, 0)],
)
def test_semantic_fallback_requires_multiple_terms_and_strong_similarity(
    db: Session,
    fake_store: VectorStore,
    masker: Masker,
    index: VectorStore,
    monkeypatch: pytest.MonkeyPatch,
    query: str,
    similarity: float,
    expected: int,
) -> None:
    _interview(db, fake_store, masker, Role.BACKEND, KAFKA, score=2)
    original = index.query

    def fixed_scores(text: str, **kwargs):
        return [h.model_copy(update={"similarity": similarity}) for h in original(text, **kwargs)]

    monkeypatch.setattr(index, "query", fixed_scores)
    assert len(search_answers(db, index, query, FakeReranker())) == expected
