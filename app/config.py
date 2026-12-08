"""Paths and settings in one place. Environment variables can override the defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    bank_path: Path
    chroma_dir: Path
    golden_path: Path
    results_dir: Path
    embed_model: str
    collection_name: str = "question_bank"


def get_settings() -> Settings:
    return Settings(
        bank_path=Path(os.getenv("BEACON_BANK_PATH", PROJECT_ROOT / "data" / "question_bank.json")),
        chroma_dir=Path(os.getenv("BEACON_CHROMA_DIR", PROJECT_ROOT / "artifacts" / "chroma")),
        golden_path=PROJECT_ROOT / "data" / "eval" / "retrieval_golden.json",
        results_dir=PROJECT_ROOT / "results",
        embed_model=os.getenv("BEACON_EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2"),
    )
