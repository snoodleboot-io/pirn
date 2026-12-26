"""Tests for :class:`Sampler`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.data_prep.sampler import Sampler
from pirn_ml.types.dataset_manifest import DatasetManifest


@KnotFactory.knot
async def emit_dataset() -> DatasetManifest:
    return DatasetManifest(
        name="customers",
        feature_names=("a",),
        row_count=1000,
        source_uri="db://x",
    )


def _make_dataset(row_count: int = 1000) -> DatasetManifest:
    return DatasetManifest(
        name="customers",
        feature_names=("a",),
        row_count=row_count,
        source_uri="db://x",
    )


class TestSamplerHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_caps_to_n(self) -> None:
        with Tapestry() as t:
            dataset = emit_dataset(_config=KnotConfig(id="dataset"))
            Sampler(
                dataset=dataset,
                n=100,
                _config=KnotConfig(id="sample"),
            )
        result = await t.run(RunRequest())
        assert result.succeeded
        out: DatasetManifest = result.outputs["sample"]
        assert out.row_count == 100
        assert out.name.endswith(":sampled")

    async def test_uses_fraction(self) -> None:
        with Tapestry() as t:
            dataset = emit_dataset(_config=KnotConfig(id="dataset"))
            Sampler(
                dataset=dataset,
                fraction=0.25,
                _config=KnotConfig(id="sample"),
            )
        result = await t.run(RunRequest())
        out: DatasetManifest = result.outputs["sample"]
        assert out.row_count == 250


class TestSamplerProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> Sampler:
        with Tapestry():
            s = Sampler.__new__(Sampler)
            object.__setattr__(s, "_config", KnotConfig(id="x"))
        return s

    async def test_rejects_both_n_and_fraction(self) -> None:
        s = self._make_knot()
        with self.assertRaises((TypeError, ValueError)):
            await s.process(dataset=_make_dataset(), n=10, fraction=0.1)

    async def test_rejects_neither_n_nor_fraction(self) -> None:
        s = self._make_knot()
        with self.assertRaises((TypeError, ValueError)):
            await s.process(dataset=_make_dataset())

    async def test_sample_is_seeded_distinct_row_positions(self) -> None:
        sampler = self._make_knot()
        first = await sampler.process(dataset=_make_dataset(50), n=10, random_seed=1)
        again = await sampler.process(dataset=_make_dataset(50), n=10, random_seed=1)
        other = await sampler.process(dataset=_make_dataset(50), n=10, random_seed=2)
        assert first.row_count == 10
        assert len(set(first.row_indices)) == 10
        assert all(0 <= row < 50 for row in first.row_indices)
        assert first.row_indices == again.row_indices
        assert first.row_indices != other.row_indices

    async def test_stratify_column_raises_not_implemented(self) -> None:
        sampler = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "Sampler: stratified sampling"):
            await sampler.process(dataset=_make_dataset(50), n=10, stratify_column="a")
