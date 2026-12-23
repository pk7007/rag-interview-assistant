"""Paths and settings in one place. Environment variables (or .env) override the defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from app.errors import ConfigError

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    bank_path: Path
    chroma_dir: Path
    golden_path: Path
    results_dir: Path
    embed_model: str
    rerank_model: str = "cross-encoder/ms-marco-MiniLM-L6-v2"
    db_path: Path = PROJECT_ROOT / "artifacts" / "beacon.sqlite3"
    cv_dir: Path = PROJECT_ROOT / "artifacts" / "cvs"  # uploaded CVs (gitignored, panel-only)
    colleges_path: Path = PROJECT_ROOT / "data" / "masking" / "colleges.json"
    tech_terms_path: Path = PROJECT_ROOT / "data" / "masking" / "tech_terms.json"
    jobs_path: Path = PROJECT_ROOT / "data" / "jobs.json"
    scoring_answers_path: Path = PROJECT_ROOT / "data" / "eval" / "scoring_answers.json"
    human_scores_path: Path = PROJECT_ROOT / "data" / "eval" / "human_scores.csv"
    spacy_model: str = "en_core_web_lg"
    ollama_host: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_timeout_s: float = 120.0
    cors_origins: tuple[str, ...] = field(
        default=("http://localhost:5173", "http://127.0.0.1:5173")
    )
    collection_name: str = "question_bank"
    # New applications per rolling minute for the whole server (BEACON_APPLICATIONS_PER_MINUTE).
    applications_per_minute: int = 20
    # Compare reads text out of stored CVs (BEACON_CV_PARSING=0 turns it off; CVs are skipped).
    cv_parsing: bool = True


def _positive_int(env_var: str, default: int) -> int:
    raw = os.getenv(env_var)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value < 1:
        raise ConfigError(f"{env_var} must be a whole number of at least 1")
    return value


def _flag(env_var: str, default: bool) -> bool:
    raw = os.getenv(env_var)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    raise ConfigError(f"{env_var} must be 1 or 0")


def _project_path(env_var: str, default: Path) -> Path:
    """Path from `env_var` (or `default`), which must stay inside the project folder.

    `make ingest` deletes and recreates the store directory, so an env override must never
    be able to point it somewhere else on the machine.
    """
    path = Path(os.getenv(env_var, default)).resolve()
    if not path.is_relative_to(PROJECT_ROOT):
        raise ValueError(f"{env_var}={path} must be inside the project folder {PROJECT_ROOT}")
    return path


_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def _local_llm_host(host: str) -> str:
    """Masked answers must stay on this machine, so the LLM host must be loopback.

    Set BEACON_ALLOW_REMOTE_LLM=1 to opt in to a remote host deliberately.
    """
    name = urlsplit(host if "://" in host else f"http://{host}").hostname or ""
    if name not in _LOOPBACK and os.getenv("BEACON_ALLOW_REMOTE_LLM") != "1":
        raise ConfigError(
            f"OLLAMA_HOST must be a local address (got host {name!r}); "
            "set BEACON_ALLOW_REMOTE_LLM=1 to allow a remote one"
        )
    return host


def get_settings() -> Settings:
    return Settings(
        bank_path=_project_path("BEACON_BANK_PATH", PROJECT_ROOT / "data" / "question_bank.json"),
        chroma_dir=_project_path("BEACON_CHROMA_DIR", PROJECT_ROOT / "artifacts" / "chroma"),
        golden_path=PROJECT_ROOT / "data" / "eval" / "retrieval_golden.json",
        results_dir=PROJECT_ROOT / "results",
        embed_model=os.getenv("BEACON_EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2"),
        rerank_model=os.getenv("BEACON_RERANK_MODEL", "cross-encoder/ms-marco-MiniLM-L6-v2"),
        db_path=_project_path("BEACON_DB_PATH", PROJECT_ROOT / "artifacts" / "beacon.sqlite3"),
        ollama_host=_local_llm_host(os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434")),
        ollama_model=os.getenv("OLLAMA_MODEL", "qwen2.5:7b"),
        applications_per_minute=_positive_int("BEACON_APPLICATIONS_PER_MINUTE", 20),
        cv_parsing=_flag("BEACON_CV_PARSING", True),
    )
