"""`make regrade-scoring-run`: re-apply today's grounding check to the model replies already
stored in results/scoring_run.json. No model call.

Why: the grounding rule changed (a quote may differ only by wrapping quote marks or end
punctuation). This measures that change alone, on the same replies. It says nothing about the
prompt change (the reference answer), which needs a fresh `make eval-scoring-run` with Ollama.

Each answer is masked again with the current masker and must give the same fingerprint as in
the run; otherwise the script stops, because the replies would be checked against other text.
Writes results/scoring_regrade.json.
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.deps import get_masker_dep
from app.kb.loader import bank_fingerprint, load_bank
from app.kb.schema import Question
from app.provenance import git_commit
from app.retrieval.retriever import RetrievedRubric, RetrievedRubricItem
from app.scoring.evaluation import load_answer_set, text_fingerprint
from app.scoring.grounding import GroundedItem, Status, check_grounding
from app.scoring.scorer import RubricScore, ScoreReply


def _rubric(question: Question) -> RetrievedRubric:
    items = tuple(
        RetrievedRubricItem(id=r.id, qid=question.id, position=n, criterion=r.criterion)
        for n, r in enumerate(question.rubric, start=1)
    )
    return RetrievedRubric(qid=question.id, items=items)


def item_statuses(grounded: list[GroundedItem], items: list[dict[str, Any]]) -> list[str]:
    """The new status of each stored item, in order. A reply can score one rubric id twice:
    the first keeps its own status and later ones are duplicates, so statuses are handed out
    per occurrence, in reply order, never looked up by rubric id alone."""
    queues: dict[str, list[str]] = defaultdict(list)
    for g in grounded:
        if g.status is not Status.MISSING:
            queues[g.rubric_id].append(g.status.value)
    out = []
    for item in items:
        queue = queues[item["rubric_id"]] if item["ai_score"] is not None else []
        out.append(queue.pop(0) if queue else Status.MISSING.value)
    return out


def main() -> int:
    s = get_settings()
    run = json.loads((s.results_dir / "scoring_run.json").read_text(encoding="utf-8"))
    bank = load_bank(s.bank_path)
    if bank_fingerprint(bank) != run["bank_sha256"]:
        print("The question bank changed since the scoring run; run make eval-scoring-run.")
        return 1
    questions = {q.id: q for q in bank.questions}
    answers = {a.id: a.answer for a in load_answer_set(s.scoring_answers_path, bank).answers}
    masker = get_masker_dep()

    before: Counter[str] = Counter()
    after: Counter[str] = Counter()
    changed: list[dict[str, str]] = []
    needing_review = 0
    for case in run["cases"]:
        masked = masker.mask(answers[case["answer_id"]]).text
        if text_fingerprint(masked) != case["answer_sha"]:
            print(f"{case['answer_id']}: masked text differs from the run; stopping.")
            return 1
        reply = ScoreReply(
            items=[
                RubricScore(
                    rubric_id=i["rubric_id"],
                    score=i["ai_score"],
                    evidence_quotes=i["evidence_quotes"],
                )
                for i in case["items"]
                if i["ai_score"] is not None
            ]
        )
        grounded = check_grounding(reply, _rubric(questions[case["qid"]]), masked)
        flagged = False
        for item, new in zip(case["items"], item_statuses(grounded, case["items"]), strict=True):
            before[item["ai_status"]] += 1
            after[new] += 1
            flagged = flagged or new != Status.ACCEPTED.value
            if new != item["ai_status"]:
                changed.append(
                    {
                        "answer_id": case["answer_id"],
                        "rubric_id": item["rubric_id"],
                        "before": item["ai_status"],
                        "after": new,
                    }
                )
        needing_review += flagged

    result = {
        "script": "scripts/regrade_scoring_run.py",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "scoring_run": {"git_commit": run["git_commit"], "model": run["model"]},
        "note": (
            "Today's grounding check applied to the model replies stored in scoring_run.json. "
            "Same replies, made with the old prompt (no reference answer): this measures the "
            "grounding rule change only, not scoring accuracy."
        ),
        "rubric_items": sum(before.values()),
        "status_before": dict(before),
        "status_after": dict(after),
        "answers_needing_review_before": run["summary"]["answers_needing_review"],
        "answers_needing_review_after": needing_review,
        "changed_items": changed,
    }
    out = s.results_dir / "scoring_regrade.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(
        f"accepted {before['accepted']} -> {after['accepted']} of {result['rubric_items']}; "
        f"answers needing review {result['answers_needing_review_before']} -> {needing_review}; "
        f"wrote {out.name}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
