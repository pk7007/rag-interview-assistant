"""Question bank: schema rules, loader errors, and the real bank file."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.config import PROJECT_ROOT, get_settings
from app.errors import BankValidationError
from app.kb.ingest import bank_to_records
from app.kb.loader import bank_fingerprint, load_bank
from app.kb.schema import Question, QuestionBank, Role
from tests.conftest import make_bank, make_question

# ---- schema -------------------------------------------------------------------------------


def test_valid_question_parses() -> None:
    q = Question.model_validate(make_question())
    assert q.role is Role.BACKEND
    assert [r.id for r in q.rubric] == ["backend-python-001-r1", "backend-python-001-r2"]


@pytest.mark.parametrize(
    ("overrides", "why"),
    [
        ({"difficulty": 4}, "difficulty above 3"),
        ({"difficulty": 0}, "difficulty below 1"),
        ({"role": "frontend"}, "unknown role"),
        ({"id": "backend-python-1"}, "id not zero-padded"),
        ({"id": "backend-sql-001"}, "id topic does not match topic field"),
        ({"topic": "Python"}, "topic not lowercase"),
        ({"extra_field": "x"}, "unknown field"),
        (
            {"rubric": [{"id": "backend-python-001-r1", "criterion": "Only one item"}]},
            "fewer than 2 rubric items",
        ),
        (
            {
                "rubric": [
                    {"id": "backend-python-001-r1", "criterion": "First criterion"},
                    {"id": "backend-python-001-r3", "criterion": "Skipped r2"},
                ]
            },
            "rubric ids not sequential",
        ),
        (
            {
                "rubric": [
                    {"id": "backend-python-002-r1", "criterion": "Wrong question id"},
                    {"id": "backend-python-002-r2", "criterion": "Wrong question id"},
                ]
            },
            "rubric ids belong to another question",
        ),
    ],
)
def test_invalid_questions_rejected(overrides: dict[str, Any], why: str) -> None:
    with pytest.raises(ValidationError):
        Question.model_validate(make_question(**overrides))


def test_duplicate_question_ids_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate question id"):
        QuestionBank.model_validate(make_bank(make_question(), make_question()))


# ---- loader -------------------------------------------------------------------------------


def _write(tmp_path: Path, content: str) -> Path:
    path = tmp_path / "bank.json"
    path.write_text(content, encoding="utf-8")
    return path


def test_load_bank_ok(tmp_path: Path) -> None:
    bank = load_bank(_write(tmp_path, json.dumps(make_bank(make_question()))))
    assert [q.id for q in bank.questions] == ["backend-python-001"]


def test_missing_file_raises_clear_error(tmp_path: Path) -> None:
    with pytest.raises(BankValidationError, match="not found"):
        load_bank(tmp_path / "nope.json")


def test_invalid_json_raises_clear_error(tmp_path: Path) -> None:
    with pytest.raises(BankValidationError, match="invalid JSON"):
        load_bank(_write(tmp_path, "{not json"))


def test_schema_error_wrapped(tmp_path: Path) -> None:
    with pytest.raises(BankValidationError):
        load_bank(_write(tmp_path, json.dumps({"version": 1, "questions": []})))


# ---- the real bank (dummy data) -----------------------------------------------------------


def test_real_bank_is_valid_and_balanced(real_bank: QuestionBank) -> None:
    per_role = Counter(q.role for q in real_bank.questions)
    assert len(real_bank.questions) >= 60
    assert set(per_role) == set(Role)
    assert min(per_role.values()) >= 15


def test_real_bank_ids_globally_unique(real_bank: QuestionBank) -> None:
    records = bank_to_records(real_bank)
    ids = [r.id for r in records]
    assert len(ids) == len(set(ids))


# ---- records ------------------------------------------------------------------------------


def test_records_one_per_question_plus_rubric() -> None:
    bank = QuestionBank.model_validate(make_bank(make_question()))
    records = bank_to_records(bank)
    assert [r.id for r in records] == [
        "backend-python-001",
        "backend-python-001-r1",
        "backend-python-001-r2",
    ]
    assert [r.metadata["kind"] for r in records] == ["question", "rubric", "rubric"]
    # The question record embeds the reference answer too.
    assert "one thread" in records[0].text.lower()
    assert all(r.metadata["qid"] == "backend-python-001" for r in records)
    assert all(r.metadata["role"] == "backend" for r in records)


# ---- fingerprint --------------------------------------------------------------------------


def test_fingerprint_ignores_formatting_but_tracks_content(tmp_path: Path) -> None:
    data = make_bank(make_question())
    compact = load_bank(_write(tmp_path, json.dumps(data)))
    (tmp_path / "pretty.json").write_text(json.dumps(data, indent=4), encoding="utf-8")
    pretty = load_bank(tmp_path / "pretty.json")
    assert bank_fingerprint(compact) == bank_fingerprint(pretty)

    changed = QuestionBank.model_validate(make_bank(make_question(question="What is a GIL?")))
    assert bank_fingerprint(changed) != bank_fingerprint(compact)


def test_directory_instead_of_file_raises_clear_error(tmp_path: Path) -> None:
    with pytest.raises(BankValidationError, match="cannot read"):
        load_bank(tmp_path)


# ---- config -------------------------------------------------------------------------------


def test_env_path_outside_project_rejected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BEACON_CHROMA_DIR", str(tmp_path))
    with pytest.raises(ValueError, match="inside the project"):
        get_settings()


def test_default_paths_are_inside_project() -> None:
    s = get_settings()
    assert s.chroma_dir.is_relative_to(PROJECT_ROOT)
    assert s.bank_path.is_relative_to(PROJECT_ROOT)
