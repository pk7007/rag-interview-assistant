"""The only module that talks to ChromaDB.

One collection holds two kinds of records, told apart by the `kind` metadata field:
  - "question": id = question id; text = question + reference answer (used to find questions)
  - "rubric":   id = rubric id;   text = the rubric criterion (fetched per question for scoring)
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings
from pydantic import BaseModel, ConfigDict

from app.errors import EmbedderMismatchError, IndexNotBuiltError
from app.retrieval.embedder import Embedder

KIND_QUESTION = "question"
KIND_RUBRIC = "rubric"


class Record(BaseModel):
    """One row to store: id, the text that gets embedded, and filterable metadata."""

    model_config = ConfigDict(frozen=True)

    id: str
    text: str
    metadata: dict[str, str | int]


class StoreHit(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    text: str
    metadata: dict[str, Any]
    similarity: float  # cosine similarity, 1.0 = same direction


def build_where(filters: Mapping[str, Any]) -> dict[str, Any] | None:
    """Turn {"role": "ml", "qid": {"$nin": [...]}} into a Chroma `where` clause.

    Chroma needs `$and` when there is more than one condition, and rejects `$and` with one.
    """
    conditions = [{key: value} for key, value in filters.items() if value is not None]
    if not conditions:
        return None
    if len(conditions) == 1:
        return conditions[0]
    return {"$and": conditions}


class VectorStore:
    def __init__(self, path: Path, embedder: Embedder, collection_name: str) -> None:
        self.embedder = embedder
        self.collection_name = collection_name
        # Telemetry off: this prototype must not send anything to outside services.
        self._client = chromadb.PersistentClient(
            path=str(path), settings=ChromaSettings(anonymized_telemetry=False)
        )

    def _collection(self) -> Any:
        try:
            collection = self._client.get_collection(self.collection_name)
        except Exception as exc:  # Chroma raises different types across versions
            raise IndexNotBuiltError(
                f"collection {self.collection_name!r} not found. Run `make ingest`."
            ) from exc
        built_with = (collection.metadata or {}).get("embedder")
        if built_with != self.embedder.name:
            raise EmbedderMismatchError(
                f"store built with {built_with!r} but the embedder is {self.embedder.name!r}. "
                "Run `make ingest` again."
            )
        return collection

    def rebuild(self, records: Sequence[Record]) -> int:
        """Drop and recreate the collection from `records`. Returns the number stored.

        Rebuilding from scratch (rather than upserting) means questions removed from the
        bank also disappear from the store, and running ingest twice gives the same result.
        """
        existing = {c.name if hasattr(c, "name") else c for c in self._client.list_collections()}
        if self.collection_name in existing:
            self._client.delete_collection(self.collection_name)
        collection = self._client.create_collection(
            name=self.collection_name,
            embedding_function=None,
            configuration={"hnsw": {"space": "cosine"}},
            metadata={"embedder": self.embedder.name},
        )
        if records:
            vectors = self.embedder.embed([r.text for r in records])
            collection.add(
                ids=[r.id for r in records],
                documents=[r.text for r in records],
                metadatas=[r.metadata for r in records],
                embeddings=vectors.tolist(),
            )
        return int(collection.count())

    def count(self) -> int:
        return int(self._collection().count())

    def query(self, text: str, k: int, filters: Mapping[str, Any]) -> list[StoreHit]:
        """Nearest records to `text` (cosine), after applying metadata `filters`."""
        collection = self._collection()
        n = min(k, int(collection.count()))
        if n <= 0:
            return []
        result = collection.query(
            query_embeddings=self.embedder.embed([text]).tolist(),
            n_results=n,
            where=build_where(filters),
            include=["documents", "metadatas", "distances"],
        )
        ids, docs = result["ids"][0], result["documents"][0]
        metas, dists = result["metadatas"][0], result["distances"][0]
        return [
            StoreHit(id=i, text=d, metadata=dict(m), similarity=1.0 - float(dist))
            for i, d, m, dist in zip(ids, docs, metas, dists, strict=True)
        ]

    def get(self, filters: Mapping[str, Any]) -> list[StoreHit]:
        """All records matching `filters` (no ranking), sorted by id."""
        result = self._collection().get(
            where=build_where(filters), include=["documents", "metadatas"]
        )
        hits = [
            StoreHit(id=i, text=d, metadata=dict(m), similarity=1.0)
            for i, d, m in zip(result["ids"], result["documents"], result["metadatas"], strict=True)
        ]
        return sorted(hits, key=lambda h: h.id)
