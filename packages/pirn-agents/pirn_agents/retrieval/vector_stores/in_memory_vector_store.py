"""``InMemoryVectorStore`` — the zero-dependency numpy reference store.

The default store for tests and examples: it needs no external service, only
numpy (already in the pirn-core closure). It keeps vectors in one
float64 matrix (with cached row norms) and answers :meth:`query` with a single
matrix-vector product over the (optionally metadata-filtered) candidate set,
selecting the top-k with ``np.argpartition``.

Two search modes:

* **exact** (default) — score every candidate;
* **approximate** — when the candidate set is larger than a probe threshold,
  score a deterministic random subsample (seeded), trading recall for latency.
  A real RAG pipeline runs against this store with no external service.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray

from pirn_agents.retrieval.embeddings.embedding_provider import EmbeddingProvider
from pirn_agents.retrieval.vector_stores.metadata_match import MetadataMatch
from pirn_agents.retrieval.vector_stores.vector_match import VectorMatch
from pirn_agents.retrieval.vector_stores.vector_memory_store import VectorMemoryStore
from pirn_agents.retrieval.vector_stores.vector_record import VectorRecord


class InMemoryVectorStore(VectorMemoryStore):
    """A numpy-backed, in-process reference :class:`VectorMemoryStore`."""

    def __init__(
        self,
        *,
        embedder: EmbeddingProvider | None = None,
        approximate: bool = False,
        probe_size: int = 1024,
        seed: int = 0,
    ) -> None:
        """Initialise an empty in-memory store.

        Args:
            embedder: Optional provider enabling text :meth:`search`.
            approximate: When ``True``, subsample candidates above
                ``probe_size`` instead of scoring them all.
            probe_size: Candidate-count threshold and subsample size for
                approximate mode. Must be a positive integer.
            seed: Seed making approximate subsampling deterministic.

        Raises:
            ValueError: If ``probe_size`` is not a positive integer.
        """
        super().__init__(embedder=embedder)
        if not isinstance(probe_size, int) or probe_size <= 0:
            raise ValueError(f"probe_size must be a positive int, got {probe_size!r}")
        # Columnar storage. Row ``r`` of ``_matrix`` is the raw float64 vector of
        # ``_ids[r]``; ``_norms[r]`` is its cached L2 norm; rows are in insertion
        # order (overwriting an id keeps its row, deleting one compacts the rest).
        self._ids: list[str] = []
        self._row_of: dict[str, int] = {}
        self._metadata: list[Mapping[str, Any]] = []
        self._documents: list[str | None] = []
        self._matrix: NDArray[np.float64] = np.empty((0, 0), dtype=np.float64)
        self._norms: NDArray[np.float64] = np.empty(0, dtype=np.float64)
        self._approximate: bool = approximate
        self._probe_size: int = probe_size
        self._seed: int = seed

    async def upsert(self, records: Sequence[VectorRecord]) -> None:
        """Insert or overwrite each record by id.

        Raises:
            ValueError: If a record's vector length differs from the vectors
                already stored (one store holds one dimensionality).
        """
        for record in records:
            vector = np.asarray(record.vector, dtype=np.float64)
            if vector.ndim != 1:
                raise ValueError(f"vector for {record.id!r} must be one-dimensional")
            if self._ids and vector.shape[0] != self._matrix.shape[1]:
                raise ValueError(
                    f"vector for {record.id!r} has dimension {vector.shape[0]}, "
                    f"store holds dimension {self._matrix.shape[1]}"
                )
            row = self._row_of.get(record.id)
            if row is None:
                row = self._append_row(record.id, vector.shape[0])
            self._matrix[row] = vector
            self._norms[row] = float(np.linalg.norm(vector))
            self._metadata[row] = dict(record.metadata)
            self._documents[row] = record.document

    def _append_row(self, record_id: str, dimension: int) -> int:
        """Reserve the next row for ``record_id``, growing capacity geometrically."""
        row = len(self._ids)
        if row == 0 and self._matrix.shape[1] != dimension:
            self._matrix = np.empty((max(1, self._matrix.shape[0]), dimension), dtype=np.float64)
        if row >= self._matrix.shape[0]:
            capacity = max(8, 2 * self._matrix.shape[0])
            grown = np.empty((capacity, dimension), dtype=np.float64)
            grown[:row] = self._matrix[:row]
            self._matrix = grown
            grown_norms = np.empty(capacity, dtype=np.float64)
            grown_norms[:row] = self._norms[:row]
            self._norms = grown_norms
        elif self._norms.shape[0] < self._matrix.shape[0]:
            grown_norms = np.empty(self._matrix.shape[0], dtype=np.float64)
            grown_norms[:row] = self._norms[:row]
            self._norms = grown_norms
        self._ids.append(record_id)
        self._row_of[record_id] = row
        self._metadata.append({})
        self._documents.append(None)
        return row

    async def get(self, key: str) -> VectorRecord | None:
        """Return the record stored under ``key``, or ``None``."""
        row = self._row_of.get(key)
        if row is None:
            return None
        return VectorRecord.create(
            id=key,
            vector=self._matrix[row].tolist(),
            metadata=self._metadata[row],
            document=self._documents[row],
        )

    async def delete(self, ids: Sequence[str]) -> None:
        """Remove every record whose id is in ``ids``."""
        doomed = {self._row_of[key] for key in ids if key in self._row_of}
        if not doomed:
            return
        count = len(self._ids)
        keep = np.ones(count, dtype=bool)
        keep[list(doomed)] = False
        self._matrix = self._matrix[:count][keep]
        self._norms = self._norms[:count][keep]
        self._ids = [key for row, key in enumerate(self._ids) if keep[row]]
        self._metadata = [meta for row, meta in enumerate(self._metadata) if keep[row]]
        self._documents = [doc for row, doc in enumerate(self._documents) if keep[row]]
        self._row_of = {key: row for row, key in enumerate(self._ids)}

    async def query(
        self,
        vector: Sequence[float],
        *,
        top_k: int = 10,
        metadata_filter: Mapping[str, Any] | None = None,
    ) -> list[VectorMatch]:
        """Return up to ``top_k`` records nearest to ``vector`` by cosine similarity.

        One matrix-vector product scores every stored row against the query using
        the cached row norms; the top ``top_k`` are picked with ``np.argpartition``
        rather than a full sort.

        **Tie order.** Hits are ordered by descending score; records with exactly
        equal scores come back in insertion order (the order their ids were first
        upserted). Ties straddling the ``top_k`` boundary are resolved the same
        way, so the result is deterministic.

        Args:
            vector: The query embedding.
            top_k: Maximum number of hits to return. Must be positive.
            metadata_filter: Optional filter applied before scoring.

        Returns:
            Hits ordered by descending cosine similarity.

        Raises:
            ValueError: If ``top_k`` is not a positive integer.
        """
        if not isinstance(top_k, int) or top_k <= 0:
            raise ValueError(f"top_k must be a positive int, got {top_k!r}")
        rows = self._candidate_rows(metadata_filter)
        if rows.size == 0:
            return []
        count = len(self._ids)
        query_vec: NDArray[np.float64] = np.asarray(vector, dtype=np.float64)
        query_norm = float(np.linalg.norm(query_vec))
        denom = self._norms[:count] * query_norm
        denom[denom == 0.0] = 1.0
        sims_all = (self._matrix[:count] @ query_vec) / denom
        sims = sims_all[rows]
        picked = self._top_k_rows(sims, rows, top_k)
        return [
            VectorMatch(
                id=self._ids[int(row)],
                score=float(sims_all[int(row)]),
                metadata=self._metadata[int(row)],
                document=self._documents[int(row)],
            )
            for row in picked
        ]

    def _candidate_rows(self, metadata_filter: Mapping[str, Any] | None) -> NDArray[np.intp]:
        """Return the (filtered, then optionally subsampled) rows to score, ascending."""
        count = len(self._ids)
        if not metadata_filter:
            rows = np.arange(count, dtype=np.intp)
        else:
            rows = np.fromiter(
                (
                    row
                    for row in range(count)
                    if MetadataMatch.matches(self._metadata[row], metadata_filter)
                ),
                dtype=np.intp,
            )
        if not self._approximate or rows.size <= self._probe_size:
            return rows
        rng = np.random.default_rng(self._seed)
        picks = rng.choice(rows.size, size=self._probe_size, replace=False)
        return np.sort(rows[picks])

    @staticmethod
    def _top_k_rows(
        sims: NDArray[np.float64], rows: NDArray[np.intp], top_k: int
    ) -> NDArray[np.intp]:
        """Return the ``top_k`` rows by descending score, ties by ascending row."""
        if sims.size > top_k:
            kth = int(np.argpartition(-sims, top_k - 1)[top_k - 1])
            threshold = float(sims.item(kth))
            if np.isnan(threshold):
                shortlist = np.arange(sims.size)
            else:
                shortlist = np.flatnonzero(sims >= threshold)
        else:
            shortlist = np.arange(sims.size)
        order = np.lexsort((rows[shortlist], -sims[shortlist]))
        return rows[shortlist[order]][:top_k]

    async def close(self) -> None:
        """Drop all records and scrub credentials."""
        self._ids = []
        self._row_of = {}
        self._metadata = []
        self._documents = []
        self._matrix = np.empty((0, 0), dtype=np.float64)
        self._norms = np.empty(0, dtype=np.float64)
        self._clear_credentials()
