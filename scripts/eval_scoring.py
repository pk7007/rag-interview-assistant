"""`make eval-scoring`: compare the AI's accepted scores with human scores; no model needed.

Reads results/scoring_run.json (from `make eval-scoring-run`) and data/eval/human_scores.csv,
uses ONLY rows a person has scored, and writes results/scoring.json. With no human scores yet
it says so and reports no metrics: numbers are never estimated (CLAUDE.md).

Agreement is on grounding-ACCEPTED items only, always shown with its coverage
(compared / (compared + flagged)), overall and per role / intended quality.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings
from app.errors import BeaconError, EvalDataError
from app.kb.loader import bank_fingerprint, load_bank
from app.prompts import scoring_prompt_sha256
from app.provenance import git_commit
from app.scoring.agreement import join, report, report_by
from app.scoring.evaluation import CaseResult, fingerprint, grounding_breakdown, load_answer_set
from app.scoring.sheet import filled_scores, read_sheet


class ScoringRun(BaseModel):
    """The parts of results/scoring_run.json this script relies on."""

    generated_at: str
    git_commit: str | None
    model: str
    prompt_sha256: str | None = None
    bank_sha256: str
    answer_set_sha256: str
    cases: list[CaseResult]


def _load_run(settings: Settings) -> tuple[ScoringRun, dict[str, str]]:
    """The last scoring run, checked against today's bank and answer set, and the current
    rubric criteria (rubric id -> text)."""
    path = settings.results_dir / "scoring_run.json"
    try:
        run = ScoringRun.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise EvalDataError(
            "results/scoring_run.json not found: run `make eval-scoring-run`"
        ) from exc
    except ValidationError as exc:
        raise EvalDataError(
            f"results/scoring_run.json is invalid ({exc.error_count()} errors)"
        ) from exc
    bank = load_bank(settings.bank_path)
    if bank_fingerprint(bank) != run.bank_sha256:
        raise EvalDataError(
            "the question bank changed since the last run: rerun `make eval-scoring-run`"
        )
    answer_set = load_answer_set(settings.scoring_answers_path, bank)
    if fingerprint(answer_set.model_dump(mode="json")) != run.answer_set_sha256:
        raise EvalDataError(
            "the answer set changed since the last run: rerun `make eval-scoring-run`"
        )
    criteria = {r.id: r.criterion for q in bank.questions for r in q.rubric}
    return run, criteria


def main() -> int:
    settings = get_settings()
    try:
        run, criteria = _load_run(settings)
        rows = read_sheet(settings.human_scores_path)
        scores = filled_scores(rows)
    except BeaconError as exc:
        print(f"scoring eval failed: {exc}", file=sys.stderr)
        return 1

    joined = join(run.cases, scores, criteria)
    overall = report(joined.pairs, joined.flagged)
    out: dict[str, Any] = {
        "script": "scripts/eval_scoring.py",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "scoring_run": {
            "generated_at": run.generated_at,
            "git_commit": run.git_commit,
            "model": run.model,
            "prompt_sha256": run.prompt_sha256,
            "matches_current_prompt": (
                run.prompt_sha256 == scoring_prompt_sha256() if run.prompt_sha256 else None
            ),
        },
        # From the scoring run itself (no human scores needed): what "accepted" is made of.
        "grounding_in_scoring_run": grounding_breakdown(run.cases),
        "human_scores": settings.human_scores_path.name,
        "sheet_rows": len(rows),
        "human_scored": len(scores),
        "not_compared": {
            "ai_item_flagged": len(joined.flagged),
            "answer_or_criterion_changed_since_scored": joined.changed,
            "not_in_latest_run": joined.unmatched,
        },
        "overall": overall,
        "by_role": report_by(joined, "role"),
        "by_intended_quality": report_by(joined, "quality"),
        "caveats": [
            "agreement is on grounding-accepted items only; read it with its coverage",
            "items are clustered by answer (several rubric items per answer), so they are "
            "not independent; per-role and per-quality slices are small",
            "intended quality is the answer writer's intent, not an independent label",
        ],
    }
    if not joined.pairs:
        out["note"] = "no human scores to compare yet; fill in human_score in the CSV"
    settings.results_dir.mkdir(parents=True, exist_ok=True)
    path = settings.results_dir / "scoring.json"
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")

    print(f"human-scored rows: {len(scores)} of {len(rows)}; compared: {len(joined.pairs)}")
    if joined.changed:
        print(f"WARNING: {joined.changed} human score(s) are for changed text: rescore them")
    agreement = overall["agreement_on_accepted_items"]
    if agreement is None:
        print("no human scores to compare yet: no agreement numbers reported")
    else:
        print(f"coverage={overall['coverage']}  agreement on accepted items: {agreement}")
    print(f"wrote results/{path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
