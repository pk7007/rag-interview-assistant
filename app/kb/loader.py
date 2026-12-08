"""Load and validate the question bank JSON file."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from app.errors import BankValidationError
from app.kb.schema import QuestionBank


def load_bank(path: Path) -> QuestionBank:
    """Read and validate `path`. Raises BankValidationError with a readable message."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise BankValidationError(f"question bank not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise BankValidationError(f"{path}: invalid JSON: {exc}") from exc
    try:
        return QuestionBank.model_validate(raw)
    except ValidationError as exc:
        raise BankValidationError(f"{path}: {exc}") from exc
