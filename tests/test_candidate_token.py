"""P03: the candidate routes need the token returned on applying, not just the session id."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlmodel import Session, SQLModel

from app.api import app
from app.candidate_auth import TOKEN_TTL, check_token
from app.db import check_schema
from app.errors import SessionNotFoundError
from app.interview.models import InterviewSession
from tests.test_api import CANDIDATE, _apply, client, cv_dir  # noqa: F401  (fixtures)

APPLY = {"req_id": "REQ-0002", "candidate": CANDIDATE}


def _apply_plain(client: TestClient) -> tuple[str, str]:  # noqa: F811
    body = _apply(client, APPLY).json()
    return body["session_id"], body["candidate_token"]


def _candidate_calls(plain: TestClient, sid: str, headers: dict[str, str]) -> list[int]:
    return [
        plain.get(f"/sessions/{sid}", headers=headers).status_code,
        plain.get(f"/sessions/{sid}/next", headers=headers).status_code,
        plain.post(
            f"/sessions/{sid}/answers", json={"qid": "x", "answer": "y"}, headers=headers
        ).status_code,
    ]


def test_token_opens_its_own_session_only(client: TestClient, db: Session) -> None:  # noqa: F811
    plain = TestClient(app)  # no automatic token: every header here is explicit
    sid, token = _apply_plain(plain)
    other_sid, other_token = _apply_plain(plain)
    ok = {"Authorization": f"Bearer {token}"}
    assert plain.get(f"/sessions/{sid}", headers=ok).status_code == 200
    assert plain.get(f"/sessions/{sid}/next", headers=ok).json()["done"] is False
    # Missing, wrong, or another session's token: the same 404 as an unknown session.
    for headers in (
        {},
        {"Authorization": "Bearer wrong"},
        {"Authorization": f"Bearer {other_token}"},
    ):
        assert _candidate_calls(plain, sid, headers) == [404, 404, 404]
    unknown = plain.get("/sessions/no-such-session", headers=ok)
    assert unknown.status_code == 404
    assert plain.get(f"/sessions/{sid}", headers={}).json() == unknown.json()
    assert other_sid != sid


def test_application_and_token_commit_together(
    client: TestClient,  # noqa: F811
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commits = []
    commit = db.commit

    def record_commit() -> None:
        commit()
        commits.append(True)

    monkeypatch.setattr(db, "commit", record_commit)
    sid, token = _apply_plain(client)
    assert len(commits) == 1
    assert check_token(db, sid, token).id == sid


def test_only_the_hash_is_stored(client: TestClient, db: Session) -> None:  # noqa: F811
    sid, token = _apply_plain(TestClient(app))
    row = db.get(InterviewSession, sid)
    assert row is not None and row.candidate_token_hash is not None
    assert token not in row.candidate_token_hash
    assert row.candidate_token_hash == hashlib.sha256(token.encode()).hexdigest()


def test_expired_token_is_refused(client: TestClient, db: Session) -> None:  # noqa: F811
    plain = TestClient(app)
    sid, token = _apply_plain(plain)
    row = db.get(InterviewSession, sid)
    assert row is not None
    row.candidate_token_expires = datetime.now(UTC) - timedelta(seconds=1)
    db.add(row)
    db.commit()
    assert _candidate_calls(plain, sid, {"Authorization": f"Bearer {token}"}) == [404, 404, 404]


def test_check_token_expiry_boundary(client: TestClient, db: Session) -> None:  # noqa: F811
    sid, token = _apply_plain(TestClient(app))
    row = db.get(InterviewSession, sid)
    assert row is not None and row.candidate_token_expires is not None
    issued = row.candidate_token_expires.replace(tzinfo=UTC) - TOKEN_TTL
    assert check_token(db, sid, token, now=issued + TOKEN_TTL - timedelta(seconds=1)).id == sid
    with pytest.raises(SessionNotFoundError):
        check_token(db, sid, token, now=issued + TOKEN_TTL)


def test_session_without_token_cannot_be_opened(client: TestClient, db: Session) -> None:  # noqa: F811
    """Sessions from before P03 have no token: the candidate screens cannot open them."""
    sid, token = _apply_plain(TestClient(app))
    row = db.get(InterviewSession, sid)
    assert row is not None
    row.candidate_token_hash = None
    row.candidate_token_expires = None
    db.add(row)
    db.commit()
    assert _candidate_calls(TestClient(app), sid, {"Authorization": f"Bearer {token}"}) == [
        404,
        404,
        404,
    ]


def test_older_database_gets_the_token_columns(tmp_path: Path) -> None:
    """A database made before P03 gains the two nullable columns in place; rows are kept."""
    engine = create_engine(f"sqlite:///{tmp_path}/old.sqlite3")
    try:
        SQLModel.metadata.create_all(engine)
        with engine.begin() as conn:  # rebuild interviewsession as it was before P03
            conn.execute(text("DROP TABLE interviewsession"))
            conn.execute(
                text(
                    "CREATE TABLE interviewsession (id VARCHAR PRIMARY KEY, role VARCHAR, "
                    "num_questions INTEGER, current_difficulty INTEGER, seed INTEGER, "
                    "status VARCHAR, created_at DATETIME)"
                )
            )
            conn.execute(
                text("INSERT INTO interviewsession VALUES ('old1','data',2,2,1,'active',NULL)")
            )
        check_schema(engine)
        columns = {c["name"] for c in inspect(engine).get_columns("interviewsession")}
        assert {"candidate_token_hash", "candidate_token_expires"} <= columns
        with Session(engine) as db:
            row = db.get(InterviewSession, "old1")
            assert row is not None and row.candidate_token_hash is None
            with pytest.raises(SessionNotFoundError):
                check_token(db, "old1", "any-token")
    finally:
        engine.dispose()
