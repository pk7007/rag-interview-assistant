"""Database engine and the per-request session dependency (overridden in tests)."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

import app.interview.models  # noqa: F401  (registers every table before create_all)
from app.config import get_settings
from app.errors import OutdatedDatabaseError


@lru_cache(maxsize=1)
def _engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # timeout: wait up to 15 s for a lock instead of failing at once when two requests write
    engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False, "timeout": 15}
    )
    SQLModel.metadata.create_all(engine)
    check_schema(engine)
    return engine


# Columns added after the first release. create_all never adds columns, so an older database
# gets them here. All may be empty: old turns fall back to the bank and attempt 0, and old
# sessions have no candidate token, so candidate screens cannot open them. Sessions without an
# application form (from before the portal) are shown to no panelist either; `make purge`
# is the way to remove them.
_ADDED_COLUMNS = {
    "turn": {
        "rubric_json": "ALTER TABLE turn ADD COLUMN rubric_json VARCHAR",
        "scoring_attempt": "ALTER TABLE turn ADD COLUMN scoring_attempt INTEGER NOT NULL DEFAULT 0",
    },
    "interviewsession": {
        "candidate_token_hash": (
            "ALTER TABLE interviewsession ADD COLUMN candidate_token_hash VARCHAR"
        ),
        "candidate_token_expires": (
            "ALTER TABLE interviewsession ADD COLUMN candidate_token_expires DATETIME"
        ),
    },
}


def check_schema(engine: Engine) -> None:
    """create_all adds missing tables but never new columns.

    - turn, interviewsession: add the newer nullable/defaulted columns in place (safe for
      existing rows).
    - humanscore without panelist_id (made before panel logins): stop with a clear fix
      instead of failing later with an SQL error."""
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table, columns in _ADDED_COLUMNS.items():
            if not inspector.has_table(table):
                continue  # create_all just made it with every column
            have = {c["name"] for c in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name not in have:
                    conn.execute(text(ddl))
    columns = {c["name"] for c in inspect(engine).get_columns("humanscore")}
    if "panelist_id" not in columns:
        raise OutdatedDatabaseError(
            "the local database predates panel logins; delete artifacts/beacon.sqlite3 "
            "(it holds dummy data only) and restart"
        )


def get_engine() -> Engine:
    """The app's database engine (tables created, schema checked)."""
    return _engine(get_settings().db_path)


def get_db() -> Iterator[Session]:
    with Session(_engine(get_settings().db_path)) as session:
        yield session
