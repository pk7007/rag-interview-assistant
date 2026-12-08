"""Load and validate the question bank JSON file."""

from __future__ import annotations

import hashlib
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
    except (OSError, UnicodeDecodeError) as exc:
        raise BankValidationError(f"{path}: cannot read file: {exc}") from exc
    try:
        return QuestionBank.model_validate(raw)
    except ValidationError as exc:
        raise BankValidationError(f"{path}: {exc}") from exc


def bank_fingerprint(bank: QuestionBank) -> str:
    """Short hash of the bank's *content* (not its file formatting).

    Stored on the ChromaDB collection at ingest, so the eval can prove which bank it ran on.
    """
    canonical = json.dumps(bank.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
