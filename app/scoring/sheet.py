"""Scoring evaluation, part 2: the human score sheet (data/eval/human_scores.csv).

People fill in `human_score`; code never does (CLAUDE.md). The sheet is BLIND: it shows the
question, the rubric item and the masked answer, but not the AI's score or the answer's
intended quality, so scorers are not anchored by what the AI said.

Re-running the evaluation regenerates the sheet but never drops or overwrites a row a person
has already scored. People edit the sheet in Excel, so reading is forgiving about what Excel
does on save (a byte-order mark, CRLF line ends) and strict about what matters (columns,
duplicate rows, score values).
"""

from __future__ import annotations

import csv
import os
from dataclasses import dataclass
from pathlib import Path

from app.errors import EvalDataError

COLUMNS = (
    "answer_id",
    "qid",
    "rubric_id",
    "question",
    "criterion",
    "answer",
    "human_score",
    "scorer",
    "notes",
)

Row = dict[str, str]
_VALID_SCORES = frozenset("012345")  # "4" yes; "4.5", "²", "-1" and "five" no

# A spreadsheet treats a cell starting with one of these as a formula. Prefix such cells with
# an apostrophe on write (and remove it on read) so opening the sheet in Excel runs nothing.
# A value that already starts with "'" gets one more, so reading removes exactly one and
# every value round-trips: _unescape(_escape(v)) == v.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _escape(value: str) -> str:
    return "'" + value if value.startswith((*_FORMULA_START, "'")) else value


def _unescape(value: str) -> str:
    return value[1:] if value.startswith("'") else value


def key(row: Row) -> tuple[str, str]:
    return row["answer_id"], row["rubric_id"]


def has_human_score(row: Row) -> bool:
    return bool(row.get("human_score", "").strip())


def read_sheet(path: Path) -> list[Row]:
    """All rows, or [] when the sheet does not exist yet."""
    if not path.exists():
        return []
    # utf-8-sig: Excel's "CSV UTF-8" adds a byte-order mark that would corrupt the first header
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise EvalDataError(
                f"{path.name} is missing columns {missing}. Save it as comma-separated "
                "'CSV UTF-8' (some Excel locales save with semicolons)."
            )
        rows = [{c: _unescape(row.get(c) or "") for c in COLUMNS} for row in reader]
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if key(row) in seen:
            raise EvalDataError(
                f"{path.name} has two rows for answer {row['answer_id']}, rubric item "
                f"{row['rubric_id']}: keep one"
            )
        seen.add(key(row))
    return rows


def write_sheet(path: Path, rows: list[Row]) -> None:
    """Write to a temporary file, then swap it in, so a crash cannot truncate people's work.
    Raises OSError (e.g. the sheet is open in Excel on Windows): the old sheet is untouched."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.tmp")
    # utf-8-sig so Excel shows non-ASCII text correctly when it opens the file
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({c: _escape(row.get(c, "")) for c in COLUMNS})
    os.replace(tmp, path)


def merge_sheet(new_rows: list[Row], existing: list[Row]) -> list[Row]:
    """New rows in order, keeping people's work:

    - a row a person has scored is kept exactly as it is (text included), so the evaluation can
      tell when the answer behind a score has since changed;
    - an unscored row takes the new text but keeps any scorer/notes already typed in;
    - a scored row that is no longer generated is kept at the end, never dropped.
    """
    old = {key(r): r for r in existing}
    merged: list[Row] = []
    for row in new_rows:
        prev = old.pop(key(row), None)
        if prev is not None and has_human_score(prev):
            merged.append(prev)
        elif prev is not None:
            merged.append(row | {c: prev[c] for c in ("scorer", "notes")})
        else:
            merged.append(row)
    merged.extend(r for r in old.values() if has_human_score(r))
    return merged


@dataclass(frozen=True)
class HumanScore:
    answer_id: str
    rubric_id: str
    answer: str  # the masked answer text the person scored
    criterion: str  # the rubric wording the person scored against
    score: int


def filled_scores(rows: list[Row]) -> list[HumanScore]:
    """Rows a person has scored. A score must be a whole number from 0 to 5."""
    scores = []
    for row in rows:
        raw = row["human_score"].strip()
        if not raw:
            continue
        if raw not in _VALID_SCORES:
            raise EvalDataError(
                f"human_scores.csv, answer {row['answer_id']}, rubric item {row['rubric_id']}: "
                "human_score must be a whole number 0-5"
            )
        scores.append(
            HumanScore(
                row["answer_id"], row["rubric_id"], row["answer"], row["criterion"], int(raw)
            )
        )
    return scores
