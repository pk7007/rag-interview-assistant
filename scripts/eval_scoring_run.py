"""`make eval-scoring-run`: score the dummy answer set with the real model (Ollama).

Writes:
- results/scoring_run.json: what the system did (scores, grounding, timings), measured here.
- data/eval/human_scores.csv: the BLIND sheet people score. Rows people already scored are kept.

Needs `ollama serve` with the configured model, and the store built by `make ingest`.
Every answer goes through the live path: mask -> retrieve rubric -> score -> ground.
Nothing is written if the model could not be reached for any answer.
"""

from __future__ import annotations

import json
import random
import sys
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.deps import get_llm, get_masker_dep, get_store
from app.errors import BeaconError, StaleIndexError
from app.kb.loader import bank_fingerprint, load_bank
from app.kb.schema import Question
from app.prompts import scoring_prompt_sha256
from app.provenance import git_commit
from app.scoring.evaluation import (
    CaseResult,
    fingerprint,
    load_answer_set,
    run_case,
    summarise,
    text_fingerprint,
)
from app.scoring.grounding import Status
from app.scoring.sheet import Row, has_human_score, merge_sheet, read_sheet, write_sheet

# The answer set lists answers in a fixed pattern of quality; the sheet shows them in a
# shuffled (but repeatable) order so row position gives scorers no hint.
SHEET_SEED = 2026


def _sheet_rows(question: Question, answer_id: str, masked_text: str) -> list[Row]:
    return [
        {
            "answer_id": answer_id,
            "qid": question.id,
            "rubric_id": r.id,
            "question": question.question,
            "criterion": r.criterion,
            "answer": masked_text,
            "human_score": "",
            "scorer": "",
            "notes": "",
        }
        for r in question.rubric
    ]


def _stale_scores(merged: list[Row], latest_text: dict[str, str]) -> int:
    """Scored rows whose answer text no longer matches the text just scored by the AI."""
    return sum(
        1
        for row in merged
        if has_human_score(row)
        and row["answer_id"] in latest_text
        and text_fingerprint(row["answer"]) != text_fingerprint(latest_text[row["answer_id"]])
    )


def main() -> int:
    settings = get_settings()
    try:
        bank = load_bank(settings.bank_path)
        answer_set = load_answer_set(settings.scoring_answers_path, bank)
        store = get_store()
        bank_hash = bank_fingerprint(bank)
        if store.info().get("bank_sha256") != bank_hash:
            raise StaleIndexError("the store was built from another bank. Run `make ingest`.")
        masker, llm = get_masker_dep(), get_llm()
        existing = read_sheet(settings.human_scores_path)  # fail early on a broken sheet

        questions = {q.id: q for q in bank.questions}
        results: list[CaseResult] = []
        masked_texts: dict[str, str] = {}
        total = len(answer_set.answers)
        for n, case in enumerate(answer_set.answers, start=1):
            result, masked_texts[case.id] = run_case(case, questions[case.qid], store, masker, llm)
            results.append(result)
            accepted = sum(i.ai_status is Status.ACCEPTED for i in result.items)
            print(
                f"[{n:>2}/{total}] {case.id} {case.qid:<26} {result.seconds:>6.1f}s  "
                f"accepted {accepted}/{len(questions[case.qid].rubric)}",
                flush=True,
            )
    except BeaconError as exc:
        print(f"scoring run failed: {exc}", file=sys.stderr)
        return 1

    summary = summarise(results)
    if summary["answers_llm_unavailable"]:
        print(
            f"the model could not be reached for {summary['answers_llm_unavailable']} "
            "answer(s): is `ollama serve` running with the model pulled? Nothing was written.",
            file=sys.stderr,
        )
        return 1

    order = [c.id for c in answer_set.answers]
    random.Random(SHEET_SEED).shuffle(order)
    by_id = {c.id: c for c in answer_set.answers}
    sheet = [
        row
        for answer_id in order
        for row in _sheet_rows(questions[by_id[answer_id].qid], answer_id, masked_texts[answer_id])
    ]
    merged = merge_sheet(sheet, existing)
    out: dict[str, Any] = {
        "script": "scripts/eval_scoring_run.py",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "model": settings.ollama_model,
        "prompt_sha256": scoring_prompt_sha256(),
        "bank_sha256": bank_hash,
        "answer_set": settings.scoring_answers_path.name,
        "answer_set_sha256": fingerprint(answer_set.model_dump(mode="json")),
        "summary": summary,
        "cases": [r.model_dump(mode="json") for r in results],
    }
    path = settings.results_dir / "scoring_run.json"
    try:
        write_sheet(settings.human_scores_path, merged)
        settings.results_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        print(
            f"could not write the outputs ({type(exc).__name__}): close human_scores.csv if "
            "it is open in Excel, then rerun",
            file=sys.stderr,
        )
        return 1

    print(json.dumps(summary, indent=2))
    stale = _stale_scores(merged, masked_texts)
    if stale:
        print(
            f"WARNING: {stale} human score(s) were given to an older version of the answer. "
            "They are kept but not compared: rescore those rows.",
            file=sys.stderr,
        )
    print(f"wrote results/{path.name} and data/eval/{settings.human_scores_path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
