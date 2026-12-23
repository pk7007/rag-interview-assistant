"""Background scoring: submit returns before the model, the candidate moves on, the panel sees
"scoring" until the worker stores the grounded scores. Fake LLM only (never a real model)."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app.api import app, get_db, get_llm, get_masker_dep, get_store
from app.api_candidate import get_schedule
from app.api_jobs import get_jobs, today
from app.assignments import assign
from app.auth import create_panelist
from app.db import _engine
from app.deps import get_cv_dir
from app.errors import IndexNotBuiltError, UnknownQuestionError
from app.interview import scoring_worker
from app.interview.models import InterviewSession, Turn, TurnStatus
from app.interview.panel import save_human_scores
from app.interview.scoring_worker import ScoringWorker, score_turn, unscored_turn_ids
from app.interview.service import InterviewService
from app.kb.schema import Role
from app.llm.client import FakeLLMClient
from app.masking import Masker
from app.report import grounded_items
from app.retrieval.retriever import get_rubric
from app.retrieval.store import VectorStore
from app.scoring.grounding import Status
from tests.conftest import grounded_reply
from tests.test_api import PASSWORD, TEST_JOBS, TODAY, _start, candidate_client


class RunNow(Executor):
    """Runs a job at once, in the calling thread (for tests of the worker's own logic)."""

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:
        future: Future[Any] = Future()
        future.set_result(fn(*args, **kwargs))
        return future


@pytest.fixture
def file_engine(tmp_path: Path) -> Iterator[Engine]:
    """A real SQLite file: the worker thread and the request use separate connections."""
    engine = _engine(tmp_path / "bg.sqlite3")
    try:
        yield engine
    finally:
        engine.dispose()
        _engine.cache_clear()


def test_submit_returns_before_scoring_and_the_panel_sees_it_scoring(
    file_engine: Engine, tmp_path: Path, fake_store: VectorStore, masker: Masker
) -> None:
    release = threading.Event()
    started = threading.Event()

    def slow_model(system: str, user: str, schema: dict[str, Any]) -> str:
        started.set()
        assert release.wait(10), "test never released the model"
        return str(grounded_reply(4)(system, user, schema))

    llm = FakeLLMClient([slow_model] * 4)
    pool = ThreadPoolExecutor(max_workers=1)
    worker = ScoringWorker(pool)

    def db() -> Iterator[Session]:
        with Session(file_engine) as s:
            yield s

    with Session(file_engine) as s:
        create_panelist(s, "panel.bg", "Bg (dummy)", PASSWORD)
        assign(s, "panel.bg", "REQ-0002")  # the position _start applies to
    app.dependency_overrides.update(
        {
            get_db: db,
            get_store: lambda: fake_store,
            get_masker_dep: lambda: masker,
            get_llm: lambda: llm,
            get_jobs: lambda: TEST_JOBS,
            today: lambda: TODAY,
            get_cv_dir: lambda: tmp_path / "cvs",
            get_schedule: lambda: (
                lambda tid: worker.enqueue(file_engine, lambda: fake_store, lambda: llm, tid)
            ),
        }
    )
    try:
        client = candidate_client()
        sid = _start(client, n=2)
        q1 = client.get(f"/sessions/{sid}/next").json()["question"]
        r = client.post(
            f"/sessions/{sid}/answers",
            json={"qid": q1["qid"], "answer": "Window functions keep every row."},
        )
        assert r.status_code == 200 and r.json()["session_complete"] is False
        assert started.wait(10)  # the model is now busy with question 1 ...

        # ... and the candidate already has question 2
        q2 = client.get(f"/sessions/{sid}/next").json()["question"]
        assert q2["position"] == 2 and q2["qid"] != q1["qid"]

        token = client.post(
            "/panel/login", json={"username": "panel.bg", "password": PASSWORD}
        ).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        report = client.get(f"/sessions/{sid}/report", headers=headers).json()
        assert report["summary"]["questions_scoring"] == 1
        assert report["questions"][0]["scoring"] is True
        assert report["questions"][0]["items"] == []
        listed = client.get("/sessions", headers=headers).json()
        assert listed[0]["questions_answered"] == 1 and listed[0]["questions_scoring"] == 1

        release.set()
        pool.shutdown(wait=True)
        report = client.get(f"/sessions/{sid}/report", headers=headers).json()
        assert report["summary"]["questions_scoring"] == 0
        assert report["questions"][0]["scoring"] is False
        assert report["questions"][0]["question_score"] == 4
    finally:
        release.set()
        app.dependency_overrides.clear()


def _service_with_queue(
    db: Session, store: VectorStore, masker: Masker, llm: FakeLLMClient
) -> tuple[InterviewService, list[int]]:
    queued: list[int] = []
    return InterviewService(db, store, masker, llm, schedule=queued.append), queued


def test_unscored_answers_are_queued_again_and_scored(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    """After a restart, a stored-but-unscored answer is found and scored (not lost)."""
    llm = FakeLLMClient([grounded_reply(3)])
    service, queued = _service_with_queue(db, fake_store, masker, llm)
    session = service.start_session(Role.DATA, num_questions=2)
    turn = service.next_question(session.id)
    assert turn is not None
    service.submit_answer(session.id, turn.qid, "Window functions keep every row.")
    assert queued == [turn.id]  # "the server stopped" before the worker ran
    assert unscored_turn_ids(db) == [turn.id]

    engine = db.get_bind()
    ScoringWorker(RunNow()).enqueue(engine, lambda: fake_store, lambda: llm, turn.id)  # type: ignore[arg-type]
    db.expire_all()
    scored = db.get(Turn, turn.id)
    assert scored is not None and scored.status == TurnStatus.ANSWERED.value
    assert scored.question_score == 3
    assert unscored_turn_ids(db) == []


def test_difficulty_adapts_from_the_last_finished_score(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    """Question 2 is picked before question 1 is scored, so adaptation lags by one question."""
    llm = FakeLLMClient([grounded_reply(5)])
    service, queued = _service_with_queue(db, fake_store, masker, llm)
    session = service.start_session(Role.DATA, num_questions=3, start_difficulty=2)
    q1 = service.next_question(session.id)
    assert q1 is not None
    service.submit_answer(session.id, q1.qid, "Window functions keep every row.")
    q2 = service.next_question(session.id)
    assert q2 is not None and q2.difficulty == 2  # q1 not scored yet: no change

    score_turn(db, fake_store, llm, queued[0])  # q1 scores 5
    stored = db.get(InterviewSession, session.id)
    assert stored is not None and stored.current_difficulty == 3


def test_old_turn_without_snapshot_goes_to_review_when_the_store_is_unavailable(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    """A turn from before rubric snapshots needs the store; if it is down, a person scores
    it, with the rubric rows rebuilt from the bank."""
    service, queued = _service_with_queue(db, fake_store, masker, FakeLLMClient([]))
    session = service.start_session(Role.DATA, num_questions=1)
    turn = service.next_question(session.id)
    assert turn is not None
    turn.rubric_json = None  # an older row
    db.commit()
    service.submit_answer(session.id, turn.qid, "Window functions keep every row.")

    def broken_store() -> VectorStore:
        raise RuntimeError("index not built")

    engine = db.get_bind()
    ScoringWorker(RunNow()).enqueue(engine, broken_store, lambda: FakeLLMClient([]), queued[0])  # type: ignore[arg-type]
    db.expire_all()
    stored = db.get(Turn, queued[0])
    assert stored is not None and stored.status == TurnStatus.ANSWERED.value
    assert grounded_items(stored)
    assert stored.needs_human_review and stored.review_reason == "scoring error; score by hand"


def test_snapshot_lets_scoring_run_while_the_store_is_unavailable(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    """The rubric was saved when the question was asked, so the index is not needed."""
    service, queued = _service_with_queue(db, fake_store, masker, FakeLLMClient([]))
    session = service.start_session(Role.DATA, num_questions=1)
    turn = service.next_question(session.id)
    assert turn is not None and turn.rubric_json
    service.submit_answer(session.id, turn.qid, "Window functions keep every row.")

    def broken_store() -> VectorStore:
        raise AssertionError("the store must not be opened")

    llm = FakeLLMClient([grounded_reply(4)])
    ScoringWorker(RunNow()).enqueue(db.get_bind(), broken_store, lambda: llm, queued[0])  # type: ignore[arg-type]
    db.expire_all()
    stored = db.get(Turn, queued[0])
    assert stored is not None and stored.status == TurnStatus.ANSWERED.value
    assert not stored.needs_human_review and stored.question_score is not None


def test_question_without_a_readable_rubric_is_not_asked(
    db: Session, fake_store: VectorStore, masker: Masker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P02: no snapshot means no question. The turn is never saved without its rubric, so it
    can never be scored later against a bank that changed in between."""
    service, _ = _service_with_queue(db, fake_store, masker, FakeLLMClient([]))
    session = service.start_session(Role.DATA, num_questions=1)

    def missing_rubric(store: VectorStore, qid: str) -> None:
        raise UnknownQuestionError(qid)

    monkeypatch.setattr("app.interview.service.get_rubric", missing_rubric)
    with pytest.raises(IndexNotBuiltError):
        service.next_question(session.id)
    db.rollback()
    assert db.exec(select(Turn).where(Turn.session_id == session.id)).first() is None


def test_scoring_a_turn_twice_does_nothing(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    llm = FakeLLMClient([grounded_reply(4)])
    service, queued = _service_with_queue(db, fake_store, masker, llm)
    session = service.start_session(Role.DATA, num_questions=1)
    turn = service.next_question(session.id)
    assert turn is not None
    service.submit_answer(session.id, turn.qid, "Window functions keep every row.")
    assert score_turn(db, fake_store, llm, queued[0]) is not None
    assert score_turn(db, fake_store, llm, queued[0]) is None  # already answered
    assert len(llm.calls) == 1


def test_an_error_while_storing_the_score_still_flags_the_turn(
    db: Session, fake_store: VectorStore, masker: Masker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Even an error outside scoring (e.g. a locked database) never leaves a turn in SCORING."""
    service, queued = _service_with_queue(db, fake_store, masker, FakeLLMClient([]))
    session = service.start_session(Role.DATA, num_questions=1)
    turn = service.next_question(session.id)
    assert turn is not None
    service.submit_answer(session.id, turn.qid, "Window functions keep every row.")

    def locked(*args: Any) -> None:
        raise RuntimeError("database is locked")

    monkeypatch.setattr(scoring_worker, "score_turn", locked)
    engine = db.get_bind()
    ScoringWorker(RunNow()).enqueue(
        engine, lambda: fake_store, lambda: FakeLLMClient([]), queued[0]
    )  # type: ignore[arg-type]
    db.expire_all()
    stored = db.get(Turn, queued[0])
    assert stored is not None and stored.status == TurnStatus.ANSWERED.value
    assert grounded_items(stored)
    assert stored.needs_human_review and stored.review_reason == "scoring error; score by hand"


def test_a_failed_enqueue_flags_the_answer_instead_of_stranding_it(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    def dead_worker(turn_id: int) -> None:
        raise RuntimeError("cannot schedule new futures after shutdown")

    service = InterviewService(db, fake_store, masker, FakeLLMClient([]), schedule=dead_worker)
    session = service.start_session(Role.DATA, num_questions=1)
    turn = service.next_question(session.id)
    assert turn is not None
    stored = service.submit_answer(session.id, turn.qid, "Window functions keep every row.")
    assert stored.status == TurnStatus.ANSWERED.value
    assert stored.needs_human_review and stored.masked_answer

    items = grounded_items(stored)
    rubric = get_rubric(fake_store, stored.qid)
    assert [(i.rubric_id, i.criterion) for i in items] == [
        (r.id, r.criterion) for r in rubric.items
    ]
    assert all(i.status == Status.MISSING and i.score is None for i in items)
    panelist = create_panelist(db, "panel.manual", "Dummy Reviewer", PASSWORD)
    assert panelist.id is not None
    rid = items[0].rubric_id
    assert save_human_scores(db, session.id, panelist.id, [(rid, 3)]) == {rid: 3}


@pytest.mark.parametrize("invalid", ["wrong_question", "wrong_item", "duplicate", "empty"])
def test_invalid_snapshot_never_supplies_manual_or_ai_criteria(
    db: Session, fake_store: VectorStore, masker: Masker, invalid: str
) -> None:
    llm = FakeLLMClient([])
    service, queued = _service_with_queue(db, fake_store, masker, llm)
    session = service.start_session(Role.DATA, num_questions=1)
    turn = service.next_question(session.id)
    assert turn is not None and turn.rubric_json
    snapshot = json.loads(turn.rubric_json)
    if invalid == "wrong_question":
        snapshot["qid"] = "unrelated"
    elif invalid == "wrong_item":
        snapshot["items"][0]["qid"] = "unrelated"
    elif invalid == "duplicate":
        snapshot["items"].append(snapshot["items"][0])
    else:
        snapshot["items"] = []
    turn.rubric_json = json.dumps(snapshot)
    db.commit()
    service.submit_answer(session.id, turn.qid, "A submitted dummy answer.")
    result = score_turn(db, fake_store, llm, queued[0])
    assert result is not None and result.needs_human_review
    assert result.masked_answer and not grounded_items(result)
    assert result.review_reason == "scoring failed; matching rubric unavailable"
    assert not llm.calls


def test_changed_question_cannot_supply_unrelated_manual_criteria(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    service, queued = _service_with_queue(db, fake_store, masker, FakeLLMClient([]))
    session = service.start_session(Role.DATA, num_questions=1)
    turn = service.next_question(session.id)
    assert turn is not None
    turn.rubric_json = None  # an older row: no snapshot, so the bank is the only source
    db.commit()
    service.submit_answer(session.id, turn.qid, "Window functions keep every row.")
    turn.question = "Earlier wording from a different bank."
    db.commit()
    scoring_worker.mark_for_human(db, queued[0], "scoring error; score by hand")
    assert turn.status == TurnStatus.ANSWERED.value and turn.masked_answer
    assert turn.needs_human_review and not grounded_items(turn)
    assert turn.review_reason == "scoring failed; matching rubric unavailable"
