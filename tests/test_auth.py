"""Panel sign-in: password hashing, lockout, expiry, disabled accounts. Dummy accounts only."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlmodel import Session, SQLModel, select

import scripts.panelist as panelist_cli
from app.auth import (
    MAX_FAILED_LOGINS,
    MAX_PASSWORD_LEN,
    create_panelist,
    current_panelist,
    hash_password,
    login,
    logout,
    set_active,
    verify_password,
)
from app.config import PROJECT_ROOT
from app.db import _engine, check_schema
from app.errors import (
    AccountLockedError,
    LoginFailedError,
    OutdatedDatabaseError,
    PanelAuthError,
    PanelistError,
)
from app.interview.models import Panelist, PanelLogin

PASSWORD = "dummy-password-123"


@pytest.fixture
def asha(db: Session) -> Panelist:
    return create_panelist(db, "Panel.Asha", "Asha (dummy)", PASSWORD)


def test_hash_is_salted_and_verifies() -> None:
    first, second = hash_password(PASSWORD), hash_password(PASSWORD)
    assert first != second  # a new salt each time
    assert PASSWORD not in first
    assert verify_password(PASSWORD, first)
    assert not verify_password("wrong-password-123", first)
    assert not verify_password(PASSWORD, "garbage")  # a malformed hash never verifies


def test_create_panelist_rules(db: Session, asha: Panelist) -> None:
    assert asha.username == "panel.asha"  # stored lower-case
    with pytest.raises(PanelistError, match="12 to 256"):
        create_panelist(db, "panel.ben", "Ben", "short")
    with pytest.raises(PanelistError, match="taken"):
        create_panelist(db, "PANEL.ASHA", "Someone", PASSWORD)


def test_login_returns_a_token_that_is_stored_only_as_a_hash(db: Session, asha: Panelist) -> None:
    token, panelist, expires_at = login(db, "panel.asha", PASSWORD)
    assert panelist.id == asha.id
    assert expires_at > datetime.now(UTC)
    assert current_panelist(db, token).id == asha.id
    stored = [row.token_hash for row in db.exec(select(PanelLogin))]
    assert token not in stored and len(stored) == 1


def test_wrong_password_and_unknown_user_give_the_same_error(db: Session, asha: Panelist) -> None:
    with pytest.raises(LoginFailedError) as wrong:
        login(db, "panel.asha", "not-the-password")
    with pytest.raises(LoginFailedError) as unknown:
        login(db, "panel.nobody", "not-the-password")
    assert str(wrong.value) == str(unknown.value)


def test_lockout_after_repeated_failures(db: Session, asha: Panelist) -> None:
    for _ in range(MAX_FAILED_LOGINS):
        with pytest.raises(LoginFailedError):
            login(db, "panel.asha", "not-the-password")
    with pytest.raises(AccountLockedError):
        login(db, "panel.asha", PASSWORD)  # even the right password is refused while locked

    asha.locked_until = datetime.now(UTC) - timedelta(seconds=1)  # lock has passed
    db.add(asha)
    db.commit()
    token, _, _ = login(db, "panel.asha", PASSWORD)
    assert token


def test_expired_and_logged_out_tokens_are_refused(db: Session, asha: Panelist) -> None:
    token, _, _ = login(db, "panel.asha", PASSWORD)
    row = db.exec(select(PanelLogin)).one()
    row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db.add(row)
    db.commit()
    with pytest.raises(PanelAuthError):
        current_panelist(db, token)

    token, _, _ = login(db, "panel.asha", PASSWORD)
    logout(db, token)
    with pytest.raises(PanelAuthError):
        current_panelist(db, token)
    with pytest.raises(PanelAuthError):
        current_panelist(db, None)


def test_disabling_signs_out_and_blocks_login(db: Session, asha: Panelist) -> None:
    token, _, _ = login(db, "panel.asha", PASSWORD)
    set_active(db, "panel.asha", False)
    with pytest.raises(PanelAuthError):
        current_panelist(db, token)
    with pytest.raises(LoginFailedError):  # same message: does not reveal the account state
        login(db, "panel.asha", PASSWORD)


def test_old_database_is_reported_clearly(tmp_path: Path, request: pytest.FixtureRequest) -> None:
    engine = create_engine(f"sqlite:///{tmp_path}/old.sqlite3")
    request.addfinalizer(engine.dispose)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE humanscore (id INTEGER PRIMARY KEY, session_id TEXT, rubric_id TEXT, "
            "score INTEGER, updated_at TEXT)"
        )
    with pytest.raises(OutdatedDatabaseError, match=r"delete artifacts/beacon.sqlite3"):
        check_schema(engine)


def test_parallel_wrong_passwords_still_lock_the_account(
    tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """Each guess uses its own database session, like real parallel requests."""
    engine = create_engine(
        f"sqlite:///{tmp_path}/beacon.sqlite3",
        connect_args={"check_same_thread": False, "timeout": 15},
    )
    request.addfinalizer(engine.dispose)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        create_panelist(db, "panel.asha", "Asha (dummy)", PASSWORD)

    def guess(_: int) -> str:
        with Session(engine) as db:
            try:
                login(db, "panel.asha", "not-the-password")
            except AccountLockedError:
                return "locked"
            except LoginFailedError:
                return "wrong"
        return "signed in"

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(guess, range(3 * MAX_FAILED_LOGINS)))
    assert "signed in" not in results
    with Session(engine) as db, pytest.raises(AccountLockedError):
        login(db, "panel.asha", PASSWORD)  # locked: lost updates would have kept it open


def test_enable_clears_a_lockout(db: Session, asha: Panelist) -> None:
    for _ in range(MAX_FAILED_LOGINS):
        with pytest.raises(LoginFailedError):
            login(db, "panel.asha", "not-the-password")
    set_active(db, " Panel.Asha ", True)
    assert login(db, "panel.asha", PASSWORD)[0]


def test_password_and_display_name_limits(db: Session, asha: Panelist) -> None:
    with pytest.raises(PanelistError, match="12 to 256"):
        create_panelist(db, "panel.long", "Long (dummy)", "x" * (MAX_PASSWORD_LEN + 1))
    with pytest.raises(PanelistError, match="display name"):
        create_panelist(db, "panel.asha2", "Asha (dummy)", PASSWORD)


def test_fresh_database_passes_the_schema_check(
    tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path}/fresh.sqlite3")
    request.addfinalizer(engine.dispose)
    SQLModel.metadata.create_all(engine)
    check_schema(engine)  # no error


def test_panelist_cli_add_and_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("BEACON_DB_PATH", str(PROJECT_ROOT / "artifacts" / "test-cli.sqlite3"))
    _engine.cache_clear()
    db_file = PROJECT_ROOT / "artifacts" / "test-cli.sqlite3"
    db_file.unlink(missing_ok=True)
    monkeypatch.setattr("getpass.getpass", lambda prompt="": PASSWORD)
    try:
        assert panelist_cli.main(["add", "panel.cli", "Cli (dummy)"]) == 0
        assert panelist_cli.main(["add", "panel.cli", "Other (dummy)"]) == 1  # taken: clean error
        assert panelist_cli.main(["list"]) == 0
        out = capsys.readouterr()
        assert "panel.cli" in out.out and PASSWORD not in out.out + out.err
    finally:
        _engine(db_file).dispose()  # Windows keeps the file locked while connections are open
        _engine.cache_clear()
        db_file.unlink(missing_ok=True)
