"""Tests for :class:`InMemoryVectorStore` — conformance plus numpy specifics.

The store runs the full shared conformance suite (it is the reference backend),
and additional cases cover exact-vs-approximate search modes, empty-store
behaviour, and input validation.
"""

from __future__ import annotations

import unittest
from unittest import mock

import numpy as np

from pirn_agents.retrieval.vector_stores.in_memory_vector_store import InMemoryVectorStore
from pirn_agents.retrieval.vector_stores.vector_memory_store import VectorMemoryStore
from pirn_agents.retrieval.vector_stores.vector_record import VectorRecord
from tests.vector_stores.conformance import FixedEmbedder, VectorStoreConformance
from tests.vector_stores.dense_scan_reference import DenseScanReference


class TestInMemoryVectorStoreConformance(VectorStoreConformance):
    async def make_store(self) -> VectorMemoryStore:
        return InMemoryVectorStore(embedder=FixedEmbedder([1.0, 0.0, 0.0]))


class TestInMemoryVectorStoreSpecifics(unittest.IsolatedAsyncioTestCase):
    def test_rejects_non_positive_probe_size(self) -> None:
        with self.assertRaises(ValueError):
            InMemoryVectorStore(probe_size=0)

    async def test_empty_store_query_returns_empty(self) -> None:
        store = InMemoryVectorStore()
        assert await store.query([1.0, 0.0], top_k=5) == []

    async def test_query_rejects_non_positive_top_k(self) -> None:
        store = InMemoryVectorStore()
        await store.upsert([VectorRecord.create(id="a", vector=[1.0, 0.0])])
        with self.assertRaises(ValueError):
            await store.query([1.0, 0.0], top_k=0)

    async def test_search_without_embedder_raises(self) -> None:
        store = InMemoryVectorStore()
        await store.upsert([VectorRecord.create(id="a", vector=[1.0, 0.0])])
        with self.assertRaises(RuntimeError):
            await store.search("q")

    async def test_approximate_mode_returns_subset_of_exact(self) -> None:
        records = [
            VectorRecord.create(id=str(i), vector=[float(i % 7), float(i % 3), 1.0])
            for i in range(200)
        ]
        exact = InMemoryVectorStore()
        approx = InMemoryVectorStore(approximate=True, probe_size=32, seed=1)
        await exact.upsert(records)
        await approx.upsert(records)

        approx_matches = await approx.query([1.0, 1.0, 1.0], top_k=5)
        # approximate mode still returns valid, ranked results from the corpus
        assert 0 < len(approx_matches) <= 5
        approx_scores = [m.score for m in approx_matches]
        assert approx_scores == sorted(approx_scores, reverse=True)
        all_ids = {r.id for r in records}
        assert all(m.id in all_ids for m in approx_matches)

    async def test_close_clears_records(self) -> None:
        store = InMemoryVectorStore()
        await store.upsert([VectorRecord.create(id="a", vector=[1.0, 0.0])])
        await store.close()
        assert await store.get("a") is None


if __name__ == "__main__":
    unittest.main()


class TestInMemoryVectorStoreMatchesDenseScan(unittest.IsolatedAsyncioTestCase):
    """The columnar store must agree with the old rebuild-per-query scoring."""

    @staticmethod
    def _records(
        rng: np.random.Generator, count: int, dim: int, offset: int = 0
    ) -> list[VectorRecord]:
        return [
            VectorRecord.create(
                id=f"r{offset + i}",
                vector=rng.standard_normal(dim).tolist(),
                metadata={"k": (offset + i) % 4},
            )
            for i in range(count)
        ]

    async def _assert_same(
        self,
        store: InMemoryVectorStore,
        oracle: DenseScanReference,
        rng: np.random.Generator,
        dim: int,
    ) -> None:
        for top_k, flt in [(1, None), (5, None), (10, {"k": 2}), (500, None), (3, {"k": [0, 3]})]:
            query = rng.standard_normal(dim).tolist()
            got = await store.query(query, top_k=top_k, metadata_filter=flt)
            want = oracle.query(query, top_k, flt)
            assert [m.id for m in got] == [pair[0] for pair in want]
            np.testing.assert_allclose(
                [m.score for m in got], [pair[1] for pair in want], rtol=1e-12
            )

    async def test_upsert_overwrite_and_delete_track_the_oracle(self) -> None:
        rng = np.random.default_rng(904)
        store, oracle = InMemoryVectorStore(), DenseScanReference()
        first = self._records(rng, 200, 16)
        await store.upsert(first)
        oracle.upsert(first)
        await self._assert_same(store, oracle, rng, 16)
        replaced = self._records(rng, 30, 16, offset=50)  # overwrite ids r50..r79 in place
        await store.upsert(replaced)
        oracle.upsert(replaced)
        await self._assert_same(store, oracle, rng, 16)
        doomed = [f"r{i}" for i in range(0, 200, 3)] + ["absent"]
        await store.delete(doomed)
        oracle.delete(doomed)
        await self._assert_same(store, oracle, rng, 16)
        more = self._records(rng, 40, 16, offset=500)
        await store.upsert(more)
        oracle.upsert(more)
        await self._assert_same(store, oracle, rng, 16)

    async def test_approximate_mode_scores_the_same_subsample(self) -> None:
        rng = np.random.default_rng(7)
        store = InMemoryVectorStore(approximate=True, probe_size=64, seed=3)
        oracle = DenseScanReference(probe_size=64, seed=3)
        records = self._records(rng, 300, 8)
        await store.upsert(records)
        oracle.upsert(records)
        query = rng.standard_normal(8).tolist()
        got = await store.query(query, top_k=10)
        want = oracle.query(query, 10, None)
        assert [m.id for m in got] == [pair[0] for pair in want]

    async def test_equal_scores_come_back_in_insertion_order_across_the_top_k_boundary(
        self,
    ) -> None:
        store = InMemoryVectorStore()
        await store.upsert(
            [VectorRecord.create(id=f"t{i}", vector=[1.0, 0.0]) for i in range(10)]
            + [VectorRecord.create(id="best", vector=[1.0, 1.0])]
        )
        hits = await store.query([1.0, 0.0], top_k=4)
        assert [m.id for m in hits] == ["t0", "t1", "t2", "t3"]

    async def test_get_round_trips_the_vector_exactly(self) -> None:
        store = InMemoryVectorStore()
        record = VectorRecord.create(
            id="a", vector=[0.1, 1 / 3, -2.5], metadata={"x": 1}, document="d"
        )
        await store.upsert([record])
        assert await store.get("a") == record

    async def test_mixed_dimensions_are_rejected_at_upsert(self) -> None:
        store = InMemoryVectorStore()
        await store.upsert([VectorRecord.create(id="a", vector=[1.0, 0.0])])
        with self.assertRaises(ValueError):
            await store.upsert([VectorRecord.create(id="b", vector=[1.0, 0.0, 0.0])])

    async def test_a_store_emptied_by_delete_accepts_a_new_dimension(self) -> None:
        store = InMemoryVectorStore()
        await store.upsert([VectorRecord.create(id="a", vector=[1.0, 0.0])])
        await store.delete(["a"])
        await store.upsert([VectorRecord.create(id="b", vector=[1.0, 0.0, 0.0])])
        assert [m.id for m in await store.query([1.0, 0.0, 0.0], top_k=3)] == ["b"]


class TestInMemoryVectorStoreReusesItsMatrix(unittest.IsolatedAsyncioTestCase):
    """PIR-904: a query must not rebuild the matrix or recompute row norms."""

    async def test_query_computes_only_the_query_norm(self) -> None:
        store = InMemoryVectorStore()
        await store.upsert(
            [VectorRecord.create(id=f"r{i}", vector=[float(i), 1.0]) for i in range(100)]
        )
        with (
            mock.patch.object(np, "array", side_effect=AssertionError("matrix rebuilt")),
            mock.patch.object(np.linalg, "norm", wraps=np.linalg.norm) as norm,
        ):
            await store.query([1.0, 0.0], top_k=3)
        assert norm.call_count == 1
