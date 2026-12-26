"""The pre-PIR-904 ``InMemoryVectorStore.query`` scoring, kept as a test oracle."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from pirn_agents.retrieval.vector_stores.metadata_match import MetadataMatch
from pirn_agents.retrieval.vector_stores.vector_record import VectorRecord


class DenseScanReference:
    """Rebuilds a matrix from tuples and scores every candidate, as the original did."""

    def __init__(self, probe_size: int | None = None, seed: int = 0) -> None:
        self._records: dict[str, VectorRecord] = {}
        self._probe_size = probe_size
        self._seed = seed

    def upsert(self, records: Sequence[VectorRecord]) -> None:
        for record in records:
            self._records[record.id] = record

    def delete(self, ids: Sequence[str]) -> None:
        for key in ids:
            self._records.pop(key, None)

    def query(
        self, vector: Sequence[float], top_k: int, metadata_filter: Mapping[str, Any] | None
    ) -> list[tuple[str, float]]:
        """Return ``(id, score)`` by descending score, ties by insertion order."""
        candidates = [
            r for r in self._records.values() if MetadataMatch.matches(r.metadata, metadata_filter)
        ]
        if self._probe_size is not None and len(candidates) > self._probe_size:
            rng = np.random.default_rng(self._seed)
            picks = rng.choice(len(candidates), size=self._probe_size, replace=False)
            candidates = [candidates[int(i)] for i in picks]
        if not candidates:
            return []
        matrix = np.array([r.vector for r in candidates], dtype=np.float64)
        query_vec = np.asarray(vector, dtype=np.float64)
        denom = np.linalg.norm(matrix, axis=1) * float(np.linalg.norm(query_vec))
        denom[denom == 0.0] = 1.0
        sims = (matrix @ query_vec) / denom
        position = {key: n for n, key in enumerate(self._records)}
        scored = [(r.id, float(s)) for r, s in zip(candidates, sims, strict=True)]
        scored.sort(key=lambda pair: (-pair[1], position[pair[0]]))
        return scored[:top_k]
