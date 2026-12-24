"""Duplicate submissions use one transaction, one session and one stored CV."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app.cv import check_cv
from app.interview.models import CandidateCV, CandidateProfile, InterviewSession
from app.interview.service import InterviewService
from app.kb.schema import Role
from app.llm.client import FakeLLMClient
from app.masking import Masker
from app.retrieval.store import VectorStore
from tests.test_api import CANDIDATE, DUMMY_PDF, client, cv_dir  # noqa: F401
from tests.test_background_scoring import file_engine  # noqa: F401


def test_repeat_and_conflicting_application(
    client: TestClient,  # noqa: F811
    cv_dir: Path,  # noqa: F811
    db: Session,
) -> None:
    key = str(uuid4())

    def apply(request_key: str, message: str, cv: bytes = DUMMY_PDF[1]):
        return client.post(
            "/sessions",
            data={
                "application": json.dumps(
                    {
                        "req_id": "REQ-0002",
                        "candidate": {**CANDIDATE, "message": message},
                    }
                )
            },
            files={"cv": (DUMMY_PDF[0], cv, DUMMY_PDF[2])},
            headers={"Idempotency-Key": request_key},
        )

    first = apply(key, "Keep this draft")
    assert first.status_code == 201
    session = db.get(InterviewSession, first.json()["session_id"])
    assert session is not None
    expires = session.candidate_token_expires
    replay = apply(key, "Keep this draft").json()
    db.refresh(session)
    assert session.candidate_token_expires == expires
    # Same session; a fresh candidate token replaces the one whose response was lost.
    assert replay["candidate_token"] != first.json()["candidate_token"]
    assert {**replay, "candidate_token": ""} == {**first.json(), "candidate_token": ""}
    assert apply(key, "Changed draft").status_code == 409
    assert apply(key, "Keep this draft", DUMMY_PDF[1] + b"changed").status_code == 409
    assert apply("predictable", "Keep this draft").status_code == 422
    assert len(db.exec(select(InterviewSession)).all()) == 1
    assert len(list(cv_dir.glob("*.pdf"))) == 1
    session.candidate_token_expires = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert apply(key, "Keep this draft").status_code == 409
    assert apply(str(uuid4()), "Keep this draft").json()["session_id"] != first.json()["session_id"]


def test_parallel_starts_store_only_one_cv(
    file_engine: Engine,  # noqa: F811
    fake_store: VectorStore,
    masker: Masker,
    tmp_path: Path,
) -> None:
    key = str(uuid4())
    cv = check_cv(DUMMY_PDF[1], DUMMY_PDF[0])
    gate = Barrier(2, timeout=10)

    def submit(_: int) -> str:
        with Session(file_engine) as db:
            service = InterviewService(db, fake_store, masker, FakeLLMClient([]))
            profile = CandidateProfile(
                session_id="", req_id="REQ-0002", job_title="Dummy", **CANDIDATE
            )
            gate.wait()
            return service.start_session(
                Role.DATA, 2, profile=profile, cv=cv, cv_dir=tmp_path, idempotency_key=key
            ).id

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert len(set(pool.map(submit, range(2)))) == 1
    with Session(file_engine) as db:
        assert len(db.exec(select(InterviewSession)).all()) == 1
        assert len(db.exec(select(CandidateCV)).all()) == 1
    assert len(list(tmp_path.glob("*.pdf"))) == 1
