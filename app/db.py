"""Database engine and the per-request session dependency (overridden in tests)."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path

from sqlalchemy import inspect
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


def check_schema(engine: Engine) -> None:
    """create_all adds missing tables but never new columns. A database made before panel
    logins has a humanscore table without panelist_id; stop with a clear fix instead of
    failing later with an SQL error."""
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
