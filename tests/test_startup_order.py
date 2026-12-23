"""Recovery work must enter the queue before the app accepts new answers."""

from functools import lru_cache
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlmodel import Session

from app import api
from app.interview.models import Turn, TurnStatus
from app.interview.service import InterviewService
from app.kb.schema import Role
from app.llm.client import FakeLLMClient
from app.masking import Masker
from app.retrieval.store import VectorStore
from tests.test_background_scoring import file_engine  # noqa: F401


def test_restart_queues_pending_before_serving(
    file_engine: Engine,  # noqa: F811
    fake_store: VectorStore,
    masker: Masker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pending: list[int] = []
    with Session(file_engine) as db:
        service = InterviewService(
            db, fake_store, masker, FakeLLMClient([]), schedule=pending.append
        )
        session = service.start_session(Role.DATA, num_questions=2)
        for _ in range(2):
            turn = service.next_question(session.id)
            assert turn is not None
            service.submit_answer(session.id, turn.qid, "Window functions preserve rows.")
        assert len(pending) == 2
        assert db.get(Turn, pending[0]).status == TurnStatus.SCORING.value

    worker = Mock()
    monkeypatch.setattr(api, "get_engine", lambda: file_engine)
    monkeypatch.setattr(api, "get_scoring_worker", lru_cache()(lambda: worker))
    with TestClient(api.create_app()):
        worker.enqueue_warm_up.assert_called_once_with(api.warm_up)
        assert [call.args[-1] for call in worker.enqueue.call_args_list] == pending
    worker.shutdown.assert_called_once()
