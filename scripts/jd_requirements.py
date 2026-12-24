"""`make jd-requirements`: list which bank questions test each job-description bullet.

Writes results/jd_requirements.json so people can check the matches the panel's candidate
list relies on (app/interview/jd_match.py). The threshold is provisional and no accuracy number
is claimed: the file shows each bullet's matched questions with their similarity, and the
closest questions below the threshold (near misses), for a human to judge.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.deps import get_store
from app.errors import BeaconError
from app.interview.jd_match import JD_MATCH_THRESHOLD, closest_questions, requirement_matches
from app.jobs import load_jobs
from app.kb.loader import bank_fingerprint, load_bank
from app.provenance import git_commit

NEAR_MISSES = 3


def main() -> int:
    settings = get_settings()
    try:
        bank = load_bank(settings.bank_path)
        board = load_jobs(settings.jobs_path)
        store = get_store()  # refuses a store built from a different bank
        text = {q.id: q.question for q in bank.questions}
        positions: list[dict[str, Any]] = []
        for job in board.jobs:
            matches = requirement_matches(store, job)
            near = dict(closest_questions(store, job, top=NEAR_MISSES))
            positions.append(
                {
                    "req_id": job.req_id,
                    "title": job.title,
                    "role": job.role.value,
                    "requirements": [
                        {
                            "requirement": m.requirement,
                            "matched": [
                                {"qid": qid, "question": text[qid], "similarity": sim}
                                for qid, sim in sorted(
                                    m.questions.items(), key=lambda kv: (-kv[1], kv[0])
                                )
                            ],
                            "near_misses": [
                                {"qid": qid, "question": text[qid], "similarity": sim}
                                for qid, sim in near[m.requirement]
                                if qid not in m.questions
                            ],
                        }
                        for m in matches
                    ],
                }
            )
    except BeaconError as exc:
        print(f"jd-requirements failed: {exc}", file=sys.stderr)
        return 1

    for position in positions:
        print(f"== {position['req_id']} {position['title']}")
        for r in position["requirements"]:
            found = ", ".join(f"{m['qid']} {m['similarity']:.2f}" for m in r["matched"])
            print(f"  {r['requirement']}: {found or 'not tested by any question'}")

    result = {
        "script": "scripts/jd_requirements.py",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "embedder": settings.embed_model,
        "bank_path": settings.bank_path.name,
        "bank_sha256": bank_fingerprint(bank),
        "jobs_path": settings.jobs_path.name,
        "threshold": JD_MATCH_THRESHOLD,
        "threshold_note": "provisional, set by reading these matches; not measured against labels",
        "positions": positions,
    }
    settings.results_dir.mkdir(parents=True, exist_ok=True)
    out = settings.results_dir / "jd_requirements.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"wrote results/{out.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
