"""Panel sign-in: password hashing, lockout, expiry, disabled accounts. Dummy accounts only."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlmodel import Session, select

from app.auth import (
    MAX_FAILED_LOGINS,
    create_panelist,
    current_panelist,
    hash_password,
    login,
    logout,
    set_active,
    verify_password,
)
from app.db import check_schema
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
    with pytest.raises(PanelistError, match="at least"):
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


def test_old_database_is_reported_clearly(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path}/old.sqlite3")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE humanscore (id INTEGER PRIMARY KEY, session_id TEXT, rubric_id TEXT, "
            "score INTEGER, updated_at TEXT)"
        )
    with pytest.raises(OutdatedDatabaseError, match=r"delete artifacts/beacon.sqlite3"):
        check_schema(engine)
