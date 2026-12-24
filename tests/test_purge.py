"""P07: purge removes every trace of an application, and only that application."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app.api import app, get_db, get_llm, get_masker_dep, get_store
from app.api_candidate import get_schedule
from app.api_jobs import get_jobs, today
from app.assignments import assign
from app.auth import create_panelist
from app.db import _engine
from app.deps import get_cv_dir
from app.interview.models import (
    ApplicationReceipt,
    CandidateCV,
    CandidateProfile,
    HumanScore,
    InterviewSession,
    ReviewEvent,
    ShortlistEntry,
    Turn,
    TurnStatus,
)
from app.llm.client import FakeLLMClient
from app.masking import Masker
from app.purge import orphan_ids, purge_sessions, sessions_older_than
from app.retrieval.embedder import FakeEmbedder
from app.retrieval.store import Record, VectorStore
from scripts import purge as purge_cli
from tests.conftest import grounded_reply
from tests.test_api import (
    PASSWORD,
    TEST_JOBS,
    TODAY,
    _answer_one,
    _sign_in,
    _start,
    candidate_client,
)

SESSION_TABLES = (
    InterviewSession,
    Turn,
    HumanScore,
    ReviewEvent,
    ShortlistEntry,
    ApplicationReceipt,
    CandidateProfile,
    CandidateCV,
)


@pytest.fixture
def setup(
    tmp_path: Path, fake_store: VectorStore, masker: Masker
) -> Iterator[tuple[Path, TestClient, Path]]:
    """A file database (so it can be reopened), two applications, scores and a shortlist."""
    db_path = tmp_path / "purge.sqlite3"
    engine = _engine(db_path)

    def db() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    with Session(engine) as s:
        create_panelist(s, "panel.p", "P (dummy)", PASSWORD)
        assign(s, "panel.p", "REQ-0002")
    app.dependency_overrides.update(
        {
            get_db: db,
            get_store: lambda: fake_store,
            get_masker_dep: lambda: masker,
            get_llm: lambda: FakeLLMClient([grounded_reply(4)] * 10),
            get_jobs: lambda: TEST_JOBS,
            today: lambda: TODAY,
            get_cv_dir: lambda: tmp_path / "cvs",
            get_schedule: lambda: None,  # score inline
        }
    )
    try:
        yield db_path, candidate_client(), tmp_path / "cvs"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
        _engine(db_path).dispose()  # a restart test may have reopened the file
        _engine.cache_clear()


def _application(client: TestClient, panel: dict[str, str]) -> str:
    sid = _start(client, n=2)
    qid = _answer_one(client, sid)
    client.put(
        f"/sessions/{sid}/human-scores",
        json={"scores": [{"rubric_id": f"{qid}-r1", "score": 3}]},
        headers=panel,
    )
    client.put(f"/shortlist/{sid}", json={"selected": True}, headers=panel)
    return sid


def _rows(engine: Engine, sid: str) -> int:
    with Session(engine) as s:
        total = 0
        for table in SESSION_TABLES:
            key = table.id if table is InterviewSession else table.session_id  # type: ignore[attr-defined]
            total += len(s.exec(select(table).where(key == sid)).all())
        return total


def test_purge_removes_one_application_everywhere_and_survives_a_restart(
    setup: tuple[Path, TestClient, Path], tmp_path: Path
) -> None:
    db_path, client, cv_dir = setup
    panel = _sign_in(client, "panel.p")
    gone, kept = _application(client, panel), _application(client, panel)
    index = VectorStore(tmp_path / "answers", FakeEmbedder(), "answers")
    index.upsert(
        [
            Record(id=f"{sid}:1:abc", text="masked answer", metadata={"session": sid})
            for sid in (gone, kept)
        ]
    )
    engine = _engine(db_path)
    before = _rows(engine, gone)
    # session, its turns, human score, review event, shortlist mark, profile, CV record
    # (no receipt: this application was sent without an Idempotency-Key)
    assert before >= 7

    with Session(engine) as s:
        dry = purge_sessions(s, [gone], cv_dir, index, dry_run=True, skip_open=False)
    assert (dry.sessions, dry.rows, dry.cv_files, dry.answer_vectors) == (1, before, 1, 1)
    assert _rows(engine, gone) == before  # a dry run deletes nothing

    with Session(engine) as s:
        done = purge_sessions(s, [gone], cv_dir, index, skip_open=False)
    assert (done.sessions, done.rows, done.cv_files, done.answer_vectors) == (1, before, 1, 1)
    assert done.file_errors == 0
    assert not list(cv_dir.glob(f"{gone}.*"))
    assert index.ids() == {f"{kept}:1:abc"}

    # Reopen the database file from scratch: the rows stay gone, the other application stays.
    engine.dispose()
    _engine.cache_clear()
    reopened = _engine(db_path)
    assert _rows(reopened, gone) == 0
    assert _rows(reopened, kept) == before
    assert len(list(cv_dir.glob(f"{kept}.*"))) == 1
    assert client.get(f"/sessions/{gone}/report", headers=panel).status_code == 404


def test_session_being_scored_is_skipped(setup: tuple[Path, TestClient, Path]) -> None:
    db_path, client, cv_dir = setup
    sid = _application(client, _sign_in(client, "panel.p"))
    engine = _engine(db_path)
    with Session(engine) as s:
        turn = s.exec(select(Turn).where(Turn.session_id == sid)).first()
        assert turn is not None
        turn.status = TurnStatus.SCORING.value
        s.add(turn)
        s.commit()
        counts = purge_sessions(s, [sid], cv_dir, None)
    assert (counts.sessions, counts.skipped_scoring, counts.rows) == (0, 1, 0)
    assert _rows(engine, sid) > 0


def test_rerun_removes_a_leftover_file_and_unknown_ids_are_harmless(
    setup: tuple[Path, TestClient, Path],
) -> None:
    db_path, _, cv_dir = setup
    engine = _engine(db_path)
    leftover = cv_dir / f"{'a' * 32}.pdf"
    cv_dir.mkdir(parents=True, exist_ok=True)
    leftover.write_bytes(b"%PDF-1.4 dummy")
    with Session(engine) as s:
        counts = purge_sessions(s, ["a" * 32, "../../not-an-id"], cv_dir, None)
    assert (counts.sessions, counts.rows, counts.cv_files) == (0, 0, 1)
    assert not leftover.exists()


def test_interview_the_candidate_can_continue_is_skipped_until_its_token_expires(
    setup: tuple[Path, TestClient, Path],
) -> None:
    db_path, client, cv_dir = setup
    sid = _application(client, _sign_in(client, "panel.p"))  # 1 of 2 answered: still active
    engine = _engine(db_path)
    with Session(engine) as s:
        counts = purge_sessions(s, [sid], cv_dir, None)
        assert (counts.sessions, counts.skipped_open) == (0, 1)
        later = datetime.now(UTC) + timedelta(hours=25)  # the 24-hour token has expired
        counts = purge_sessions(s, [sid], cv_dir, None, now=later)
    assert (counts.sessions, counts.skipped_open) == (1, 0)
    assert _rows(engine, sid) == 0


def test_orphan_ids_finds_files_and_vectors_without_a_session(
    setup: tuple[Path, TestClient, Path], tmp_path: Path
) -> None:
    db_path, client, cv_dir = setup
    kept = _application(client, _sign_in(client, "panel.p"))
    old, young, ghost = "b" * 32, "c" * 32, "d" * 32
    (cv_dir / f"{old}.pdf").write_bytes(b"%PDF-1.4 dummy")
    (cv_dir / f"{young}.pdf").write_bytes(b"%PDF-1.4 dummy")
    index = VectorStore(tmp_path / "answers", FakeEmbedder(), "answers")
    index.upsert(
        [
            Record(id=f"{sid}:1:abc", text="masked answer", metadata={"session": sid})
            for sid in (kept, ghost)
        ]
    )
    later = datetime.now(UTC) + timedelta(minutes=30)
    for path in cv_dir.iterdir():  # every file is old except the young one
        if path.stem != young:
            stamp = (later - timedelta(hours=2)).timestamp()
            os.utime(path, (stamp, stamp))
    with Session(_engine(db_path)) as s:
        found = orphan_ids(s, cv_dir, index, now=later)
    assert found == sorted([old, ghost])  # not the live session, not the just-written file


def test_older_than_selects_by_creation_date(setup: tuple[Path, TestClient, Path]) -> None:
    db_path, client, _ = setup
    sid = _application(client, _sign_in(client, "panel.p"))
    engine = _engine(db_path)
    with Session(engine) as s:
        now = datetime.now(UTC)
        assert sessions_older_than(s, 30, now=now) == []
        assert sessions_older_than(s, 30, now=now + timedelta(days=31)) == [sid]


def test_cli_dry_run_prints_counts_only(
    setup: tuple[Path, TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    db_path, client, cv_dir = setup
    sid = _application(client, _sign_in(client, "panel.p"))
    monkeypatch.setattr(purge_cli, "get_engine", lambda: _engine(db_path))
    monkeypatch.setattr(
        purge_cli,
        "get_answer_index",
        lambda: VectorStore(tmp_path / "ix", FakeEmbedder(), "answers"),
    )
    monkeypatch.setattr(purge_cli, "get_settings", lambda: type("S", (), {"cv_dir": cv_dir})())
    assert purge_cli.main(["--session", sid]) == 0
    out = capsys.readouterr().out
    assert "would remove: 1 session(s)" in out and "Nothing was deleted" in out
    assert sid not in out and "Dummy" not in out
    assert _rows(_engine(db_path), sid) > 0
    assert purge_cli.main(["--session", sid, "--yes"]) == 0
    assert "removed: 1 session(s)" in capsys.readouterr().out
    assert _rows(_engine(db_path), sid) == 0


def test_partial_purge_is_a_failed_command(
    setup: tuple[Path, TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path, _, _ = setup
    monkeypatch.setattr(purge_cli, "get_engine", lambda: _engine(db_path))
    monkeypatch.setattr(purge_cli, "get_answer_index", lambda: None)
    monkeypatch.setattr(
        purge_cli, "purge_sessions", lambda *a, **kw: purge_cli.PurgeCounts(file_errors=1)
    )
    assert purge_cli.main(["--session", "dummy", "--yes"]) == 1
