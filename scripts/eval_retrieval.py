"""`make eval`: score question retrieval on the golden set; write results/retrieval.json.

Every number this prints comes from running the store against the golden file.
It refuses to run if the store was built from a different bank (run `make ingest`).
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.errors import BeaconError, StaleIndexError
from app.kb.loader import bank_fingerprint, load_bank
from app.provenance import git_commit
from app.retrieval.embedder import SentenceTransformerEmbedder
from app.retrieval.evaluation import RANK_DEPTH, TOP_K, EvalReport, Metrics, evaluate, load_golden
from app.retrieval.hybrid import CrossEncoderReranker
from app.retrieval.store import VectorStore
from app.scoring.evaluation import fingerprint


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
        reranker = CrossEncoderReranker(settings.rerank_model)
        reports: dict[str, EvalReport] = {
            "vector": evaluate(store, golden, mode="vector"),
            "hybrid": evaluate(store, golden, mode="hybrid"),
            "hybrid_rerank": evaluate(store, golden, mode="hybrid_rerank", reranker=reranker),
        }
    except BeaconError as exc:
        print(f"eval failed: {exc}", file=sys.stderr)
        return 1

    for mode, rep in reports.items():
        print(f"== {mode}")
        _print_row("overall", rep.overall)
        for role, m in rep.by_role.items():
            _print_row(role, m)
        print(f"missed in top {TOP_K}: {list(rep.overall.misses_at_5) or 'none'}")
    report = reports["vector"]  # the top-level numbers stay the vector baseline

    result = {
        "script": "scripts/eval_retrieval.py",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "embedder": settings.embed_model,
        "bank_path": settings.bank_path.name,
        "bank_sha256": expected_hash,
        "golden_set": settings.golden_path.name,
        "golden_sha256": fingerprint([item.model_dump(mode="json") for item in golden]),
        "store_records": info["count"],
        "top_k": TOP_K,
        "rank_depth": RANK_DEPTH,
        "overall": _metrics_json(report.overall),
        "by_role": {role: _metrics_json(m) for role, m in report.by_role.items()},
        "reranker": settings.rerank_model,
        "modes": {
            mode: {
                "overall": _metrics_json(rep.overall),
                "by_role": {role: _metrics_json(m) for role, m in rep.by_role.items()},
            }
            for mode, rep in reports.items()
        },
    }
    settings.results_dir.mkdir(parents=True, exist_ok=True)
    out = settings.results_dir / "retrieval.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"wrote results/{out.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
