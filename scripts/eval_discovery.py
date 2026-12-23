"""Local synthetic passage benchmark. Does not touch applications or alter the bank."""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from time import perf_counter

from app.config import PROJECT_ROOT, get_settings
from app.deps import get_masker_dep, get_reranker, get_store
from app.interview.discovery import match_passages, passages, remove_placeholders
from app.provenance import git_commit

# Each query has exactly one expected CV line or no relevant line (0).
LINES = [
    "Implemented Flask REST APIs in Python for an order tracking application.",
    "Optimised SQL queries with composite indexes and execution plans in PostgreSQL.",
    "Built streaming ETL pipelines using Kafka and Spark.",
    "Reduced read latency with Redis caches and expiry policies.",
    "Packaged services using Docker and deployed to a Kubernetes cluster.",
    "Trained a neural network for image classification using PyTorch.",
    "Evaluated fraud detection models using precision and recall.",
    "Wrote automated regression tests with pytest and reviewed pull requests.",
    "Created interactive dashboards in Tableau for sales analysts.",
    "Maintained Java Spring Boot applications.",
]
CASES = {
    "Python REST APIs": 1,
    "Write and tune SQL for reporting and analytics": 2,
    "Kafka": 3,
    "database query optimization": 2,
    "stream processing": 3,
    "caching with Redis": 4,
    "container orchestration": 5,
    "Kubernetes deployment": 5,
    "deep learning for computer vision": 6,
    "precision and recall": 7,
    "Write automated tests and take part in code reviews": 8,
    "Tableau": 9,
    "Java": 10,
    "JavaScript": 0,
    "C++": 0,
    "Android development": 0,
    "payroll administration": 0,
    "network routing protocols": 0,
}


HOLDOUT_LINES = [
    "Scheduled nightly data workflows with Apache Airflow.",
    "Provisioned AWS cloud infrastructure with Terraform modules.",
    "Implemented API request throttling with a token bucket algorithm.",
    "Monitored service health using Prometheus metrics and Grafana dashboards.",
    "Developed a React web interface with TypeScript.",
    "Designed relational schemas and normalised tables in MySQL.",
    "Created continuous integration pipelines with Jenkins.",
    "Deployed a trained classifier for real-time predictions.",
]
HOLDOUT = {
    "Airflow": 1,
    "batch workflow scheduling": 1,
    "Terraform on AWS": 2,
    "infrastructure as code": 2,
    "API rate limiting": 3,
    "observability and monitoring": 4,
    "Grafana dashboards": 4,
    "React frontend development": 5,
    "relational database design": 6,
    "continuous integration": 7,
    "Deploy machine learning models": 8,
    "Apache Kafka": 0,
    "iOS applications": 0,
    "legal contracts": 0,
    "C#": 0,
    "cryptocurrency trading": 0,
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--holdout", action="store_true")
    holdout = parser.parse_args().holdout
    cases, lines = (HOLDOUT, HOLDOUT_LINES) if holdout else (CASES, LINES)
    masker, embedder, reranker = get_masker_dep(), get_store().embedder, get_reranker()
    queries = [remove_placeholders(masker.mask(q).text) for q in cases]
    parts = passages("demo", "CV", masker.mask("\n".join(lines)).text)
    start = perf_counter()
    hits = match_passages([q for q in queries if q], parts, embedder, reranker).get("demo", [])
    elapsed = perf_counter() - start
    found = {e.requirement: int(e.source.split()[-1]) for e in hits}
    rows = [
        {"query": q, "expected": expected, "returned": found.get(q, 0)}
        for q, expected in zip(queries, cases.values(), strict=True)
    ]
    result = {
        # Provenance, as in scripts/eval_answer_search.py: ties the numbers to the code.
        "script": "scripts/eval_discovery.py",
        "generated_at": datetime.now(UTC).isoformat(),
        "git_commit": git_commit(),
        "working_tree_sha256": {
            name: hashlib.sha256((PROJECT_ROOT / name).read_bytes()).hexdigest()
            for name in (
                "scripts/eval_discovery.py",
                "app/interview/discovery.py",
                "app/retrieval/hybrid.py",
            )
        },
        "set": "holdout" if holdout else "tuning",
        "scope": "Author-written synthetic CV passages. Zero means no matching passage.",
        "embedder": embedder.name,
        "reranker": reranker.name,
        "seconds_including_model_load": round(elapsed, 2),
        "correct_hits": sum(r["returned"] == r["expected"] != 0 for r in rows),
        "positive_queries": sum(bool(n) for n in cases.values()),
        "correct_empty": sum(r["returned"] == r["expected"] == 0 for r in rows),
        "negative_queries": sum(not n for n in cases.values()),
        "lines": lines,
        "cases": rows,
    }
    results_dir = get_settings().results_dir
    results_dir.mkdir(exist_ok=True)
    target = results_dir / ("discovery_holdout.json" if holdout else "discovery.json")
    target.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print({k: v for k, v in result.items() if k not in ("lines", "cases")})
    print([r for r in rows if r["returned"] != r["expected"]])


if __name__ == "__main__":
    main()
