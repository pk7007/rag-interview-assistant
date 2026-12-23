"""Time what a candidate waits for, over HTTP against a running backend (make run).

Applies once, then answers N questions: times apply, "next question" and "submit answer".
Scoring runs in the background, so submit time does not include the model. Dummy data only.
Writes results/latency.json.  Usage: python scripts/measure_latency.py [base_url] [n]
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from app.config import PROJECT_ROOT, get_settings
from app.kb.loader import load_bank
from app.provenance import git_commit

OUT = PROJECT_ROOT / "results" / "latency.json"
DUMMY_CV = b"%PDF-1.4\n% dummy\n%%EOF\n"
DUMMY_FORM = {
    "first_name": "Dummyfirst",
    "last_name": "Dummylast",
    "email": "dummy@example.com",
    "phone": "+91 90000 00000",
    "experience": "1-3 years",
    "message": "Latency run (dummy).",
}


def _timed(call: Callable[[], httpx.Response]) -> tuple[httpx.Response, float]:
    start = time.perf_counter()
    response = call()
    response.raise_for_status()
    return response, time.perf_counter() - start


def _summary(xs: list[float]) -> dict[str, Any]:
    return {
        "n": len(xs),
        "median_s": round(statistics.median(xs), 3),
        "max_s": round(max(xs), 3),
        "all_s": [round(x, 3) for x in xs],
    }


def main(base_url: str, n: int) -> None:
    answers = {q.id: q.reference_answer for q in load_bank(get_settings().bank_path).questions}
    client = httpx.Client(base_url=base_url, timeout=300)
    req_id = client.get("/jobs").json()[0]["req_id"]
    form = json.dumps({"req_id": req_id, "candidate": DUMMY_FORM})
    cv = {"cv": ("dummy.pdf", DUMMY_CV, "application/pdf")}
    r, apply_s = _timed(lambda: client.post("/sessions", data={"application": form}, files=cv))
    sid = r.json()["session_id"]
    # The interview routes need the candidate token from applying (P03), as the browser sends it.
    client.headers["Authorization"] = f"Bearer {r.json()['candidate_token']}"
    nexts, submits = [], []
    for _ in range(n):
        r, t = _timed(lambda: client.get(f"/sessions/{sid}/next"))
        nexts.append(t)
        qid = r.json()["question"]["qid"]
        body = {"qid": qid, "answer": answers[qid]}
        _, t = _timed(lambda b=body: client.post(f"/sessions/{sid}/answers", json=b))
        submits.append(t)
    result = {
        "script": "scripts/measure_latency.py",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "base_url": base_url,
        "note": "One run on one machine. Submit excludes scoring, which runs in the background.",
        "apply_s": round(apply_s, 3),
        "next_question": _summary(nexts),
        "submit_answer": _summary(submits),
    }
    OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    main(url, int(sys.argv[2]) if len(sys.argv) > 2 else 5)
