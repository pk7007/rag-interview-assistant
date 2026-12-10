"""The dummy job board (data/jobs.json) and the prep suggestions built from the question bank."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.config import get_settings
from app.errors import BankValidationError, JobNotFoundError
from app.jobs import label, load_jobs, prep_topics
from app.kb.loader import load_bank
from app.kb.schema import Role


def test_real_job_board_is_valid_and_covers_every_role() -> None:
    board = load_jobs(get_settings().jobs_path)
    assert {job.role for job in board.jobs} == set(Role)
    assert all(job.apply_before > job.posted_at for job in board.jobs)


def test_unknown_req_id() -> None:
    with pytest.raises(JobNotFoundError):
        load_jobs(get_settings().jobs_path).get("REQ-9999")


def test_invalid_board_is_a_clear_error(tmp_path: Path) -> None:
    good = json.loads(get_settings().jobs_path.read_text(encoding="utf-8"))
    bad = {**good, "jobs": [good["jobs"][0], good["jobs"][0]]}  # duplicate req_id
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(BankValidationError, match="unique"):
        load_jobs(path)


def test_prep_topics_come_from_the_bank_for_that_role_only() -> None:
    bank = load_bank(get_settings().bank_path)
    topics = prep_topics(bank, Role.DATA)
    data_topics = {label(q.topic) for q in bank.questions if q.role == Role.DATA}
    assert {t.topic for t in topics} == data_topics
    assert all(1 <= len(t.concepts) <= 6 for t in topics)


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("sql", "SQL"),
        ("api_design", "API design"),
        ("deep_learning", "Deep learning"),
        ("data-quality", "Data quality"),
    ],
)
def test_label(word: str, expected: str) -> None:
    assert label(word) == expected
