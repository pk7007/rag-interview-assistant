"""The shared, cached builders for the store, masker and LLM.

Used by the API (as FastAPI dependencies, overridden in tests) and by the evaluation scripts,
so an offline script gets exactly the objects the live interview uses without importing the
web app.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from app.config import Settings, get_settings
from app.errors import IndexNotBuiltError
from app.interview.scoring_worker import ScoringWorker
from app.kb.loader import bank_fingerprint, load_bank
from app.llm.client import LLMClient, OllamaClient
from app.masking import Masker, bank_words, get_masker
from app.retrieval.embedder import SentenceTransformerEmbedder
from app.retrieval.hybrid import CrossEncoderReranker, Reranker
from app.retrieval.store import VectorStore

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_store() -> VectorStore:
    """The vector store, checked against the question bank on disk.

    If the bank was edited after `make ingest`, the store would still serve the old questions
    and rubrics (and grounding would accept the old rubric ids), so refuse with a clear error.
    A raised error is not cached, so the app recovers once the index is rebuilt.
    """
    s = get_settings()
    store = VectorStore(s.chroma_dir, SentenceTransformerEmbedder(s.embed_model), s.collection_name)
    check_bank_matches(store, bank_fingerprint(load_bank(s.bank_path)))
    return store


def check_bank_matches(store: VectorStore, bank_hash: str) -> None:
    """Raise IndexNotBuiltError if the store was built from a different question bank."""
    built_from = store.info().get("bank_sha256")
    if built_from != bank_hash:
        raise IndexNotBuiltError(
            "the question bank changed since the index was built. Run `make ingest` again."
        )


@lru_cache(maxsize=1)
def get_masker_dep() -> Masker:
    s: Settings = get_settings()
    bank = load_bank(s.bank_path)
    texts = [
        text
        for q in bank.questions
        for text in (q.question, q.reference_answer, *(r.criterion for r in q.rubric))
    ]
    return get_masker(s.colleges_path, s.tech_terms_path, tuple(bank_words(texts)), s.spacy_model)


def get_cv_dir() -> Path:
    """Where uploaded CVs are stored (a dependency, so tests can use a temporary folder)."""
    return get_settings().cv_dir


def get_cv_parsing() -> bool:
    """Whether Compare may read text out of stored CVs (BEACON_CV_PARSING)."""
    return get_settings().cv_parsing


@lru_cache(maxsize=1)
def get_llm() -> LLMClient:
    s = get_settings()
    return OllamaClient(s.ollama_host, s.ollama_model, s.ollama_timeout_s)


@lru_cache(maxsize=1)
def get_scoring_worker() -> ScoringWorker:
    """The one background scoring thread for this server process."""
    return ScoringWorker()


@lru_cache(maxsize=1)
def get_reranker() -> Reranker:
    """The cross-encoder that re-orders the top hybrid results (loaded on first search)."""
    return CrossEncoderReranker(get_settings().rerank_model)


ANSWERS_COLLECTION = "answers"


@lru_cache(maxsize=1)
def get_answer_index() -> VectorStore:
    """Vectors of MASKED answers for the panel's answer search (same embedder as the bank)."""
    return VectorStore(get_settings().chroma_dir, get_store().embedder, ANSWERS_COLLECTION)


def warm_up() -> None:
    """Load the masker, the embedder and the reranker before the first request needs them.

    Loading them takes several seconds; without this, the first application or search after a
    restart is the one that waits. Run in a background thread at startup; a failure here only
    means the first request loads the model instead, so it is logged and ignored.
    """
    try:
        get_masker_dep().mask("warm up")
        get_store().embedder.embed(["warm up"])
        get_reranker().score("warm up", ["warm up"])
        log.info("models loaded")
    except Exception as exc:  # e.g. the index is not built yet; requests report that clearly
        log.warning("warm-up skipped: %s", type(exc).__name__)
