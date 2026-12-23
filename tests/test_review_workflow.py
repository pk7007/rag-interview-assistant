"""Panel retries, history and legacy session recovery. No external models."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlmodel import Session

from app.api import app, get_llm
from app.auth import create_panelist
from app.deps import get_scoring_worker
from app.errors import InvalidHumanScoreError, ReviewConflictError
from app.interview.answer_search import search_answers
from app.interview.models import InterviewSession, SessionStatus, TurnStatus
from app.interview.panel import claim_retry, list_sessions, save_human_scores, session_report
from app.interview.scoring_worker import mark_for_human, pending_attempts, score_turn
from app.interview.service import InterviewService, release_interrupted_turns
from app.kb.schema import Role
from app.llm.client import FakeLLMClient
from app.masking import Masker
from app.retrieval.hybrid import FakeReranker
from app.retrieval.store import VectorStore
from tests.conftest import grounded_reply
from tests.test_answer_search import index  # noqa: F401
from tests.test_api import PASSWORD, _sign_in, _start, client, panel  # noqa: F401
from tests.test_background_scoring import file_engine  # noqa: F401


@pytest.fixture
def failed(client: TestClient, panel: dict[str, str]) -> tuple[str, str]:  # noqa: F811
    app.dependency_overrides[get_llm] = lambda: FakeLLMClient(["bad", "bad"])
    sid = _start(client)
    path = f"/sessions/{sid}"
    qid = client.get(path + "/next").json()["question"]["qid"]
    response = client.post(
        path + "/answers", json={"qid": qid, "answer": "Window functions keep every row."}
    )
    assert response.status_code == 200
    q = client.get(path + "/report", headers=panel).json()["questions"][0]
    assert q["retry_version"] == 0
    return path, q["items"][0]["rubric_id"]


def test_score_history_and_other_reviewer_cannot_retry(
    client: TestClient,  # noqa: F811
    panel: dict[str, str],  # noqa: F811
    failed: tuple[str, str],
) -> None:
    path, rid = failed
    other = _sign_in(client, "panel.ben")
    retry = path + "/turns/1/retry"
    history = path + "/review-history"
    assert client.get(history).status_code == 401
    assert client.get("/sessions/no-such/review-history", headers=other).status_code == 404
    assert client.post(retry, json={"version": 0}).status_code == 401
    for value in [0, 0, 4, None]:
        response = client.put(
            path + "/human-scores",
            headers=panel,
            json={"scores": [{"rubric_id": rid, "score": value}]},
        )
        assert response.status_code == 200
        if value is not None:
            assert client.post(retry, json={"version": 0}, headers=other).status_code == 409
    result = client.get(history, headers=other)
    assert result.headers["cache-control"] == "no-store"
    assert [(e["previous"], e["score"]) for e in result.json()] == [(4, None), (0, 4), (None, 0)]
    assert "Window functions" not in result.text
    assert result.json()[0]["created_at"].endswith("Z")


def test_retry_is_versioned_and_does_not_steer_difficulty(
    client: TestClient,  # noqa: F811
    panel: dict[str, str],  # noqa: F811
    failed: tuple[str, str],
    db: Session,
    fake_store: VectorStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, _ = failed
    sid = path.split("/")[-1]
    worker = Mock()
    app.dependency_overrides[get_scoring_worker] = lambda: worker

    def retry():
        return client.post(path + "/turns/1/retry", headers=panel, json={"version": 0})

    previous = db.get(InterviewSession, sid).current_difficulty
    assert retry().status_code == 202
    assert retry().status_code == 409
    worker.enqueue.assert_called_once()
    turn_id = worker.enqueue.call_args.args[3]
    assert pending_attempts(db) == [(turn_id, 1)]
    mark_for_human(db, turn_id, "stale", attempt=0)
    assert pending_attempts(db) == [(turn_id, 1)]
    turn = score_turn(db, fake_store, FakeLLMClient([grounded_reply(5)]), turn_id)
    assert turn.question_score == 5
    assert db.get(InterviewSession, sid).current_difficulty == previous
    assert retry().status_code == 409
    assert client.get(path + "/review-history", headers=panel).json()[0]["retry_attempt"] == 1
    assert (
        client.get(path + "/report", headers=panel).json()["questions"][0]["retry_version"] is None
    )


def test_enqueue_failure_restores_manual_review(
    client: TestClient,  # noqa: F811
    panel: dict[str, str],  # noqa: F811
    failed: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, rid = failed
    worker = Mock()
    worker.enqueue.side_effect = RuntimeError("unavailable")
    app.dependency_overrides[get_scoring_worker] = lambda: worker
    response = client.post(path + "/turns/1/retry", headers=panel, json={"version": 0})
    assert response.status_code == 503  # the queue is down: not a conflict, score by hand
    assert response.json()["error"] == "scoring_unavailable"
    q = client.get(path + "/report", headers=panel).json()["questions"][0]
    assert not q["scoring"] and q["retry_version"] == 1
    assert q["items"][0]["rubric_id"] == rid


def test_retry_and_manual_write_are_mutually_exclusive(
    file_engine: Engine,  # noqa: F811
    fake_store: VectorStore,
    masker: Masker,
) -> None:
    with Session(file_engine) as db:
        actor = create_panelist(db, "test.actor", "Dummy", PASSWORD).id
        service = InterviewService(db, fake_store, masker, FakeLLMClient(["bad", "bad"]))
        sid = service.start_session(Role.DATA, num_questions=1).id
        qid = service.next_question(sid).qid
        service.submit_answer(sid, qid, "Dummy answer for review.")
        rid = session_report(db, sid).questions[0].items[0].rubric_id
    gate = Barrier(2, timeout=10)

    def run(retry: bool) -> bool:
        with Session(file_engine) as db:
            gate.wait()
            try:
                if retry:
                    claim_retry(db, sid, 1, actor, 0)
                else:
                    save_human_scores(db, sid, actor, [(rid, 4)])
                return True
            except (InvalidHumanScoreError, ReviewConflictError):
                return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(run, [True, False])) == 1
    with Session(file_engine) as db:
        q = session_report(db, sid).questions[0]
        assert q.scoring != bool(q.human_scores)


def test_interrupted_final_turn_without_profile_is_recoverable(
    db: Session,
    fake_store: VectorStore,
    masker: Masker,
    index: VectorStore,  # noqa: F811
) -> None:
    service = InterviewService(db, fake_store, masker, FakeLLMClient([grounded_reply(4)]))
    session = service.start_session(Role.DATA, num_questions=1)
    turn = service.next_question(session.id)
    session.status = SessionStatus.COMPLETED.value
    turn.status = TurnStatus.SCORING.value
    db.commit()
    assert release_interrupted_turns(db) == 1
    assert session.status == SessionStatus.ACTIVE.value
    service.submit_answer(session.id, turn.qid, "Window functions keep every row.")
    assert list_sessions(db)[0].candidate_name is None
    assert session_report(db, session.id).candidate is None
    hits = search_answers(db, index, "window functions", FakeReranker())
    assert hits[0].candidate_name is None and hits[0].session_id == session.id
