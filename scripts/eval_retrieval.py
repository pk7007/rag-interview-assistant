"""`make eval`: score question retrieval on the golden set; write results/retrieval.json.

Every number this prints comes from running the store against the golden file.
It refuses to run if the store was built from a different bank (run `make ingest`).
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from app.config import PROJECT_ROOT, get_settings
from app.errors import BeaconError, StaleIndexError
from app.kb.loader import bank_fingerprint, load_bank
from app.retrieval.embedder import SentenceTransformerEmbedder
from app.retrieval.evaluation import RANK_DEPTH, TOP_K, Metrics, evaluate, load_golden
from app.retrieval.store import VectorStore


def _git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip() or None


def _metrics_json(m: Metrics) -> dict[str, Any]:
    return asdict(m) | {"misses_at_5": list(m.misses_at_5)}


def _print_row(label: str, m: Metrics) -> None:
    print(
        f"{label:<8} n={m.n:<3} recall@1={m.recall_at_1:.3f}  "
        f"recall@5={m.recall_at_5:.3f}  MRR={m.mrr:.3f}"
    )


def main() -> int:
    settings = get_settings()
    store = VectorStore(
        settings.chroma_dir,
        SentenceTransformerEmbedder(settings.embed_model),
        settings.collection_name,
    )
    try:
        golden = load_golden(settings.golden_path)
        expected_hash = bank_fingerprint(load_bank(settings.bank_path))
        info = store.info()
        if info.get("bank_sha256") != expected_hash:
            raise StaleIndexError(
                f"store was built from bank {info.get('bank_sha256')!r}, but "
                f"{settings.bank_path.name} is {expected_hash!r}. Run `make ingest`."
            )
        report = evaluate(store, golden)
    except BeaconError as exc:
        print(f"eval failed: {exc}", file=sys.stderr)
        return 1

    _print_row("overall", report.overall)
    for role, m in report.by_role.items():
        _print_row(role, m)
    print(f"missed in top {TOP_K}: {list(report.overall.misses_at_5) or 'none'}")

    result = {
        "script": "scripts/eval_retrieval.py",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": _git_commit(),
        "embedder": settings.embed_model,
        "bank_path": settings.bank_path.name,
        "bank_sha256": expected_hash,
        "golden_set": settings.golden_path.name,
        "store_records": info["count"],
        "top_k": TOP_K,
        "rank_depth": RANK_DEPTH,
        "overall": _metrics_json(report.overall),
        "by_role": {role: _metrics_json(m) for role, m in report.by_role.items()},
    }
    settings.results_dir.mkdir(parents=True, exist_ok=True)
    out = settings.results_dir / "retrieval.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"wrote results/{out.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
