"""The only module that talks to ChromaDB.

One collection holds two kinds of records, told apart by the `kind` metadata field:
  - "question": id = question id; embedded text = question + reference answer
  - "rubric":   id = rubric id;   embedded text = the rubric criterion

The collection's own metadata records which embedder built it and a hash of the bank,
so a stale or mismatched store is detected instead of silently giving wrong results.
"""

from __future__ import annotations

import contextlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import chromadb
from chromadb.api.models.Collection import Collection
from chromadb.config import Settings as ChromaSettings
from chromadb.errors import NotFoundError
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


class StoredRecord(BaseModel):
    """A row read back by id/filter (no ranking, so no similarity)."""

    model_config = ConfigDict(frozen=True)

    id: str
    text: str
    metadata: dict[str, Any]


class StoreHit(StoredRecord):
    """A row returned by a similarity search."""

    similarity: float  # cosine similarity; 1.0 = same direction


def build_where(filters: Mapping[str, Any]) -> dict[str, Any] | None:
    """Turn {"role": "ml", "qid": {"$nin": [...]}} into a Chroma `where` clause.

    None values are skipped. Chroma needs `$and` for 2+ conditions and rejects it for one.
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

    # ---- read side ------------------------------------------------------------------------

    def _collection(self) -> Collection:
        try:
            collection = self._client.get_collection(self.collection_name)
        except NotFoundError as exc:
            raise IndexNotBuiltError(
                f"collection {self.collection_name!r} not found. Run `make ingest`."
            ) from exc
        built_with = (collection.metadata or {}).get("embedder", "<missing>")
        if built_with != self.embedder.name:
            raise EmbedderMismatchError(
                f"store built with {built_with!r} but the embedder is {self.embedder.name!r}. "
                "Run `make ingest` again."
            )
        return collection

    def info(self) -> dict[str, Any]:
        """The collection's metadata (embedder, bank hash) plus its record count."""
        collection = self._collection()
        return {**(collection.metadata or {}), "count": int(collection.count())}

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
        ids, docs = result["ids"][0], result["documents"][0]  # type: ignore[index]
        metas, dists = result["metadatas"][0], result["distances"][0]  # type: ignore[index]
        return [
            StoreHit(id=i, text=d, metadata=dict(m), similarity=1.0 - float(dist))
            for i, d, m, dist in zip(ids, docs, metas, dists, strict=True)
        ]

    def get(self, filters: Mapping[str, Any]) -> list[StoredRecord]:
        """All records matching `filters`, sorted by id."""
        result = self._collection().get(
            where=build_where(filters), include=["documents", "metadatas"]
        )
        records = [
            StoredRecord(id=i, text=d, metadata=dict(m))
            for i, d, m in zip(
                result["ids"],
                result["documents"],  # type: ignore[arg-type]
                result["metadatas"],  # type: ignore[arg-type]
                strict=True,
            )
        ]
        return sorted(records, key=lambda r: r.id)

    # ---- write side -----------------------------------------------------------------------

    def ids(self) -> set[str]:
        """Every record id in the collection (an empty set if it does not exist yet)."""
        try:
            return set(self._collection().get(include=[])["ids"])
        except IndexNotBuiltError:
            return set()

    def delete(self, ids: Sequence[str]) -> int:
        """Remove these records (used by scripts/purge.py). Returns how many existed."""
        present = self.ids() & set(ids)
        if present:
            self._collection().delete(ids=sorted(present))
        return len(present)

    def upsert(self, records: Sequence[Record]) -> None:
        """Add or replace `records`, creating the collection on first use.

        For an index that grows over time (masked answers), unlike `rebuild`, which replaces
        the whole question bank. The embedder name is still checked, so vectors from two
        different models are never mixed in one collection.
        """
        if not records:
            return
        collection = self._client.get_or_create_collection(
            name=self.collection_name,
            embedding_function=None,
            configuration={"hnsw": {"space": "cosine"}},
            metadata={"embedder": self.embedder.name},
        )
        built_with = (collection.metadata or {}).get("embedder", "<missing>")
        if built_with != self.embedder.name:
            raise EmbedderMismatchError(
                f"collection {self.collection_name!r} was built with {built_with!r}, "
                f"not {self.embedder.name!r}"
            )
        collection.upsert(
            ids=[r.id for r in records],
            documents=[r.text for r in records],
            metadatas=[r.metadata for r in records],  # type: ignore[arg-type]
            embeddings=self.embedder.embed([r.text for r in records]).tolist(),
        )

    def rebuild(self, records: Sequence[Record], bank_hash: str) -> int:
        """Replace the collection with `records`. Returns the number stored.

        Embeddings are computed *before* the old collection is deleted, so a failure while
        embedding (e.g. the model cannot be downloaded) leaves the existing store intact.
        Rebuilding from scratch also means deleted questions disappear and reruns are
        idempotent.
        """
        vectors = self.embedder.embed([r.text for r in records]) if records else None
        with contextlib.suppress(NotFoundError):  # first ingest: nothing to delete
            self._client.delete_collection(self.collection_name)
        collection = self._client.create_collection(
            name=self.collection_name,
            embedding_function=None,
            configuration={"hnsw": {"space": "cosine"}},
            metadata={"embedder": self.embedder.name, "bank_sha256": bank_hash},
        )
        if records and vectors is not None:
            collection.add(
                ids=[r.id for r in records],
                documents=[r.text for r in records],
                metadatas=[r.metadata for r in records],  # type: ignore[arg-type]
                embeddings=vectors.tolist(),
            )
        return int(collection.count())
