"""Prompt templates live here as .txt files (CLAUDE.md: prompts live in app/prompts/*.txt)."""

from __future__ import annotations

from functools import cache
from pathlib import Path
from string import Template

_DIR = Path(__file__).resolve().parent


@cache
def load_prompt(name: str) -> Template:
    """Load app/prompts/<name>.txt as a string.Template ($placeholders)."""
    return Template((_DIR / f"{name}.txt").read_text(encoding="utf-8"))
