"""`make eval`: score question retrieval on the golden set; write results/retrieval.json.

Every number this prints comes from running the store against the golden file.
Run `make ingest` first.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import asdict
from datetime import UTC, datetime

from app.config import PROJECT_ROOT, get_settings
from app.errors import BeaconError
from app.retrieval.embedder import SentenceTransformerEmbedder
from app.retrieval.evaluation import RANK_DEPTH, evaluate, load_golden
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


def _sha256(path_bytes: bytes) -> str:
    return hashlib.sha256(path_bytes).hexdigest()[:16]


def main() -> int:
    settings = get_settings()
    golden = load_golden(settings.golden_path)
    store = VectorStore(
        settings.chroma_dir,
        SentenceTransformerEmbedder(settings.embed_model),
        settings.collection_name,
    )
    try:
        metrics = evaluate(store, golden)
        records = store.count()
    except BeaconError as exc:
        print(f"eval failed: {exc}", file=sys.stderr)
        return 1

    print(
        f"queries={metrics.n}  recall@1={metrics.recall_at_1:.3f}  "
        f"recall@5={metrics.recall_at_5:.3f}  MRR={metrics.mrr:.3f}"
    )
    print(f"missed in top 5: {list(metrics.misses_at_5) or 'none'}")

    result = {
        "script": "scripts/eval_retrieval.py",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": _git_commit(),
        "embedder": settings.embed_model,
        "bank_sha256": _sha256(settings.bank_path.read_bytes()),
        "golden_set": settings.golden_path.relative_to(PROJECT_ROOT).as_posix(),
        "golden_sha256": _sha256(settings.golden_path.read_bytes()),
        "store_records": records,
        "rank_depth": RANK_DEPTH,
        "metrics": asdict(metrics) | {"misses_at_5": list(metrics.misses_at_5)},
    }
    settings.results_dir.mkdir(parents=True, exist_ok=True)
    out = settings.results_dir / "retrieval.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out.relative_to(PROJECT_ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
