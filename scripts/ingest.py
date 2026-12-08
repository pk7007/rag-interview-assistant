"""`make ingest`: validate data/question_bank.json and (re)build the ChromaDB store."""

from __future__ import annotations

import sys
import time

from app.config import get_settings
from app.errors import BeaconError
from app.kb.ingest import ingest
from app.kb.loader import load_bank
from app.retrieval.embedder import SentenceTransformerEmbedder
from app.retrieval.store import VectorStore


def main() -> int:
    settings = get_settings()
    start = time.perf_counter()
    try:
        bank = load_bank(settings.bank_path)
        store = VectorStore(
            settings.chroma_dir,
            SentenceTransformerEmbedder(settings.embed_model),
            settings.collection_name,
        )
        stored = ingest(bank, store)
    except BeaconError as exc:
        print(f"ingest failed: {exc}", file=sys.stderr)
        return 1
    rubric_items = sum(len(q.rubric) for q in bank.questions)
    print(
        f"ingested {len(bank.questions)} questions + {rubric_items} rubric items = "
        f"{stored} records into {settings.chroma_dir} "
        f"(embedder={settings.embed_model}, {time.perf_counter() - start:.1f}s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
