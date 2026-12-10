"""The shared, cached builders for the store, masker and LLM.

Used by the API (as FastAPI dependencies, overridden in tests) and by the evaluation scripts,
so an offline script gets exactly the objects the live interview uses without importing the
web app.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from app.config import Settings, get_settings
from app.kb.loader import load_bank
from app.llm.client import LLMClient, OllamaClient
from app.masking import Masker, bank_words, get_masker
from app.retrieval.embedder import SentenceTransformerEmbedder
from app.retrieval.store import VectorStore


@lru_cache(maxsize=1)
def get_store() -> VectorStore:
    s = get_settings()
    return VectorStore(s.chroma_dir, SentenceTransformerEmbedder(s.embed_model), s.collection_name)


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


@lru_cache(maxsize=1)
def get_llm() -> LLMClient:
    s = get_settings()
    return OllamaClient(s.ollama_host, s.ollama_model, s.ollama_timeout_s)
