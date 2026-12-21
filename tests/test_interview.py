"""Question selection rules and the interview service (FakeLLMClient + real masking)."""

from __future__ import annotations

import json
import random

import pytest
from sqlmodel import Session

from app.errors import (
    AnswerMismatchError,
    InterviewCompleteError,
    MaskingError,
    SessionNotFoundError,
)
from app.interview.panel import session_report
from app.interview.selector import next_difficulty, pick_next_question
from app.interview.service import InterviewService
from app.kb.schema import Role
from app.llm.client import FakeLLMClient
from app.masking import Masker
from app.retrieval.retriever import list_questions
from app.retrieval.store import VectorStore
from tests.conftest import grounded_reply

# ---- selector -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("current", "score", "expected"),
    [(2, 4.5, 3), (3, 5.0, 3), (2, 1.0, 1), (1, 0.0, 1), (2, 3.0, 2), (2, None, 2)],
)
def test_next_difficulty(current: int, score: float | None, expected: int) -> None:
    assert next_difficulty(current, score) == expected


def test_list_questions_filters(fake_store: VectorStore) -> None:
    hits = list_questions(fake_store, role="ml", difficulty=1)
    assert hits and all(h.role is Role.ML and h.difficulty == 1 for h in hits)
    assert all(h.similarity is None for h in hits)


def test_pick_prefers_uncovered_topic_and_skips_asked(fake_store: VectorStore) -> None:
    sql_d2 = {h.qid for h in list_questions(fake_store, role="data", difficulty=2)}
    for seed in range(10):
        hit = pick_next_question(
            fake_store, "data", 2, asked_ids=set(), covered_topics={"sql"}, rng=random.Random(seed)
        )
        assert hit is not None and hit.topic == "pipelines"
    hit = pick_next_question(
        fake_store, "data", 2, asked_ids=sql_d2, covered_topics=set(), rng=random.Random(0)
    )
    assert hit is not None and hit.qid not in sql_d2


def test_pick_falls_back_to_nearest_difficulty(fake_store: VectorStore) -> None:
    hard = {h.qid for h in list_questions(fake_store, role="ml", difficulty=3)}
    hit = pick_next_question(
        fake_store, "ml", 3, asked_ids=hard, covered_topics=set(), rng=random.Random(0)
    )
    assert hit is not None and hit.difficulty == 2


def test_pick_returns_none_when_role_exhausted(fake_store: VectorStore) -> None:
    every_ml = {h.qid for h in list_questions(fake_store, role="ml")}
    assert pick_next_question(fake_store, "ml", 2, every_ml, set(), random.Random(0)) is None


def test_pick_is_reproducible_with_same_seed(fake_store: VectorStore) -> None:
    a = pick_next_question(fake_store, "backend", 2, set(), set(), random.Random(42))
    b = pick_next_question(fake_store, "backend", 2, set(), set(), random.Random(42))
    assert a == b


# ---- service ------------------------------------------------------------------------------------


def _service(db: Session, store: VectorStore, masker: Masker, replies: list) -> InterviewService:  # type: ignore[type-arg]
    return InterviewService(db, store, masker, FakeLLMClient(replies))


def test_full_interview_flow(db: Session, fake_store: VectorStore, masker: Masker) -> None:
    service = _service(db, fake_store, masker, [grounded_reply(4)] * 3)
    session = service.start_session(Role.BACKEND, num_questions=3)

    asked = []
    for _ in range(3):
        turn = service.next_question(session.id)
        assert turn is not None
        assert service.next_question(session.id) == turn  # re-asks the open question
        asked.append(turn.qid)
        answered = service.submit_answer(
            session.id, turn.qid, "My name is Rahul Sharma. The answer uses one thread at a time."
        )
        assert answered.question_score == 4
        assert not answered.needs_human_review

    assert len(set(asked)) == 3
    assert service.next_question(session.id) is None
    report = session_report(db, session.id)
    assert report.status == "completed"
    assert report.summary.questions_answered == 3
    assert report.summary.flagged_items == 0
    assert report.summary.mean_question_score == 4
    for q in report.questions:
        assert q.human_scores == []  # never filled by the app
        assert "Rahul" not in (q.masked_answer or "")


def test_raw_answer_never_stored_or_sent(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    llm = FakeLLMClient([grounded_reply(3)])
    service = InterviewService(db, fake_store, masker, llm)
    session = service.start_session(Role.DATA, num_questions=1)
    turn = service.next_question(session.id)
    assert turn is not None
    raw = "I'm Priya Raman (priya@example.com, 9876543210) from Anna University. Joins match rows."
    stored = service.submit_answer(session.id, turn.qid, raw)

    sent = llm.calls[0]["user"]
    for secret in ("Priya", "Raman", "priya@example.com", "9876543210", "Anna University"):
        assert secret not in sent
        assert secret not in (stored.masked_answer or "")
        assert secret not in (stored.grounded_items_json or "")
    assert json.loads(stored.mask_counts_json or "{}")["EMAIL"] == 1


def test_llm_failure_marks_review_and_flow_continues(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    service = _service(db, fake_store, masker, ["garbage", "garbage", grounded_reply(4)])
    session = service.start_session(Role.ML, num_questions=2)
    first = service.next_question(session.id)
    assert first is not None
    result = service.submit_answer(session.id, first.qid, "Dropout zeroes activations.")
    assert result.needs_human_review
    assert result.question_score is None
    assert "scoring failed" in (result.review_reason or "")
    # The full rubric is still recorded (all MISSING), so the panel can score every item.
    stored = json.loads(result.grounded_items_json or "[]")
    assert stored and all(i["status"] == "missing" for i in stored)

    second = service.next_question(session.id)  # the interview carries on
    assert second is not None
    assert not service.submit_answer(
        session.id, second.qid, "Adam adapts rates."
    ).needs_human_review


def test_ungrounded_scores_are_flagged(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    def invented_quote(system: str, user: str, schema: dict) -> str:  # type: ignore[type-arg]
        rid = user.split("- [", 1)[1].split("]", 1)[0]
        return json.dumps(
            {"items": [{"rubric_id": rid, "score": 5, "evidence_quotes": ["never said this"]}]}
        )

    service = _service(db, fake_store, masker, [invented_quote])
    session = service.start_session(Role.BACKEND, num_questions=1)
    turn = service.next_question(session.id)
    assert turn is not None
    result = service.submit_answer(session.id, turn.qid, "Something short.")
    assert result.needs_human_review
    assert result.question_score is None  # nothing accepted, nothing counted
    assert "grounding" in (result.review_reason or "")


def test_wrong_qid_rejected(db: Session, fake_store: VectorStore, masker: Masker) -> None:
    service = _service(db, fake_store, masker, [])
    session = service.start_session(Role.BACKEND, num_questions=1)
    service.next_question(session.id)
    with pytest.raises(AnswerMismatchError):
        service.submit_answer(session.id, "backend-python-999", "answer")


def test_answer_after_completion_rejected(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    service = _service(db, fake_store, masker, [grounded_reply(3)])
    session = service.start_session(Role.BACKEND, num_questions=1)
    turn = service.next_question(session.id)
    assert turn is not None
    service.submit_answer(session.id, turn.qid, "One thread at a time.")
    with pytest.raises(InterviewCompleteError):
        service.submit_answer(session.id, turn.qid, "again")


def test_unknown_session(db: Session, fake_store: VectorStore, masker: Masker) -> None:
    with pytest.raises(SessionNotFoundError):
        _service(db, fake_store, masker, []).next_question("nope")


def test_masking_failure_stores_nothing(
    db: Session, fake_store: VectorStore, masker: Masker, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = FakeLLMClient([])
    service = InterviewService(db, fake_store, masker, llm)
    session = service.start_session(Role.BACKEND, num_questions=1)
    turn = service.next_question(session.id)
    assert turn is not None

    def broken(text: str) -> None:
        raise MaskingError("masking failed")

    monkeypatch.setattr(masker, "mask", broken)
    with pytest.raises(MaskingError):
        service.submit_answer(session.id, turn.qid, "Rahul Sharma here")
    assert llm.calls == []  # nothing reached the LLM
    db.refresh(turn)
    assert turn.masked_answer is None and turn.status == "asked"


# ---- review fixes ------------------------------------------------------------------------------


def test_second_submit_while_scoring_is_rejected(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    """Simulates a double-click: a 2nd submit arrives while the 1st is still being scored."""
    holder: dict[str, object] = {}
    good = grounded_reply(4)

    def submit_again_meanwhile(system: str, user: str, schema: dict) -> str:  # type: ignore[type-arg]
        with pytest.raises(AnswerMismatchError):
            service.submit_answer(holder["sid"], holder["qid"], "Second copy of my answer.")  # type: ignore[arg-type]
        return good(system, user, schema)

    service = _service(db, fake_store, masker, [submit_again_meanwhile])
    session = service.start_session(Role.DATA, num_questions=2)
    turn = service.next_question(session.id)
    assert turn is not None
    holder.update(sid=session.id, qid=turn.qid)
    result = service.submit_answer(session.id, turn.qid, "Window functions keep every row.")
    assert result.question_score == 4  # the first submit still completes normally


def test_candidate_gets_the_next_question_while_the_last_one_is_scored(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    """A SCORING turn is answered: the candidate does not wait for the model."""
    seen: dict[str, object] = {}

    def peek(system: str, user: str, schema: dict) -> str:  # type: ignore[type-arg]
        seen["open"] = service.next_question(seen["sid"])  # type: ignore[arg-type]
        return grounded_reply(4)(system, user, schema)

    service = _service(db, fake_store, masker, [peek])
    session = service.start_session(Role.DATA, num_questions=2)
    seen["sid"] = session.id
    turn = service.next_question(session.id)
    assert turn is not None
    service.submit_answer(session.id, turn.qid, "Window functions keep every row.")
    nxt = seen["open"]
    assert nxt is not None and nxt.position == 2 and nxt.qid != turn.qid  # type: ignore[attr-defined]


def test_crash_during_scoring_keeps_the_answer_for_a_human(
    db: Session, fake_store: VectorStore, masker: Masker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The masked answer is already stored, so an error while scoring never loses it and never
    blocks the candidate: the question goes to human review instead."""
    import app.interview.scoring_worker as worker_module

    def broken_rubric(*args: object, **kwargs: object) -> None:
        raise RuntimeError("store went away")

    service = _service(db, fake_store, masker, [grounded_reply(4)])
    session = service.start_session(Role.DATA, num_questions=2)
    turn = service.next_question(session.id)
    assert turn is not None
    turn.rubric_json = None  # an older row, so the worker asks the (broken) store
    db.commit()
    monkeypatch.setattr(worker_module, "get_rubric", broken_rubric)
    result = service.submit_answer(session.id, turn.qid, "Window functions keep every row.")
    assert result.status == "answered"
    assert result.masked_answer is not None
    assert result.needs_human_review and result.question_score is None
    assert result.review_reason == "scoring error; score by hand"
    assert service.next_question(session.id) is not None  # the candidate carries on


def test_partly_flagged_answer_gets_no_question_score(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    """One good item + one invented quote: no partial mean, difficulty does not move."""

    def half_grounded(system: str, user: str, schema: dict) -> str:  # type: ignore[type-arg]
        reply = json.loads(grounded_reply(5)(system, user, schema))
        reply["items"][-1]["evidence_quotes"] = ["words never said here"]
        return json.dumps(reply)

    service = _service(db, fake_store, masker, [half_grounded])
    session = service.start_session(Role.DATA, num_questions=2, start_difficulty=2)
    turn = service.next_question(session.id)
    assert turn is not None
    result = service.submit_answer(session.id, turn.qid, "Window functions keep every row.")
    assert result.needs_human_review
    assert result.question_score is None
    assert service.get_session(session.id).current_difficulty == 2
