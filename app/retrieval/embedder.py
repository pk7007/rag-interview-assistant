"""Embedders turn text into vectors. All return L2-normalized float32 arrays, shape (n, dim).

We compute embeddings ourselves (instead of letting ChromaDB do it) so tests can swap in
FakeEmbedder: no model download, no network, fully deterministic.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Sequence
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

Matrix = npt.NDArray[np.float32]

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class Embedder(Protocol):
    name: str

    def embed(self, texts: Sequence[str]) -> Matrix: ...


class FakeEmbedder:
    """Hashed bag-of-words vectors. Texts sharing words get similar vectors. For tests only."""

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim
        self.name = f"fake-bow-{dim}"

    def _bucket(self, token: str) -> int:
        digest = hashlib.blake2b(token.encode(), digest_size=8).digest()
        return int.from_bytes(digest, "little") % self.dim

    def embed(self, texts: Sequence[str]) -> Matrix:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for token in _TOKEN_RE.findall(text.lower()):
                out[row, self._bucket(token)] += 1.0
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        norms[norms == 0] = 1.0  # empty text stays a zero vector instead of NaN
        return (out / norms).astype(np.float32)


class SentenceTransformerEmbedder:
    """The real embedder (all-MiniLM-L6-v2 by default). Loads the model on first use."""

    def __init__(self, model_name: str) -> None:
        self.name = model_name
        self._model: Any = None

    def embed(self, texts: Sequence[str]) -> Matrix:
        if self._model is None:
            # The model is downloaded once from Hugging Face; send no usage telemetry.
            os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.name)
        vectors = self._model.encode(
            list(texts), convert_to_numpy=True, normalize_embeddings=True, show_progress_bar=False
        )
        return np.asarray(vectors, dtype=np.float32)
