"""Tests for :class:`DaskCompute`."""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import MagicMock, patch

try:
    import dask.dataframe as dd
    import pandas as pd
except ImportError as _e:
    raise unittest.SkipTest("dask not installed") from _e

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.run_request import RunRequest
from pirn.nodes.source import Source
from pirn.tapestry import Tapestry

from pirn_data.lazy.dask.dask_compute import DaskCompute
from pirn_data.lazy.dask.dask_dataframe import DaskDataFrame
from pirn_data.lazy.dask.dask_execution_receipt import DaskExecutionReceipt


def _dask_batch() -> DaskDataFrame:
    frame = dd.from_pandas(pd.DataFrame({"x": [1, 2, 3]}), npartitions=1)
    return DaskDataFrame(frame=frame)


@KnotFactory.knot
async def emit_batch() -> DaskDataFrame:
    return _dask_batch()


@KnotFactory.knot
async def emit_large_batch() -> DaskDataFrame:
    frame = dd.from_pandas(pd.DataFrame({"x": range(1000)}), npartitions=4)
    return DaskDataFrame(frame=frame)


@KnotFactory.knot
async def emit_empty_batch() -> DaskDataFrame:
    frame = dd.from_pandas(pd.DataFrame({"x": []}), npartitions=1)
    return DaskDataFrame(frame=frame)


class TestDaskCompute(unittest.IsolatedAsyncioTestCase):
    async def test_default_returns_receipt(self) -> None:
        with Tapestry() as t:
            batch = emit_batch(_config=KnotConfig(id="batch"))
            DaskCompute(batch=batch, _config=KnotConfig(id="sink"))
        result = await t.run(RunRequest())
        out = result.outputs["sink"]
        assert isinstance(out, DaskExecutionReceipt)
        assert out.row_count == 3

    async def test_return_pandas(self) -> None:
        with Tapestry() as t:
            batch = emit_batch(_config=KnotConfig(id="batch"))
            DaskCompute(batch=batch, return_pandas=True, _config=KnotConfig(id="sink"))
        result = await t.run(RunRequest())
        out = result.outputs["sink"]
        assert isinstance(out, pd.DataFrame)
        assert len(out) == 3

    async def test_writer_mode_calls_writer(self) -> None:
        writer = MagicMock()
        with Tapestry() as t:
            batch = emit_batch(_config=KnotConfig(id="batch"))
            DaskCompute(
                batch=batch,
                target_path="/tmp/out",
                writer=writer,
                _config=KnotConfig(id="sink"),
            )
        result = await t.run(RunRequest())
        writer.assert_called_once()
        out = result.outputs["sink"]
        assert isinstance(out, DaskExecutionReceipt)
        assert out.target_path == "/tmp/out"


class TestWiring(unittest.IsolatedAsyncioTestCase):
    async def test_return_pandas_from_knot(self) -> None:
        @KnotFactory.knot
        async def emit_flag() -> bool:
            return True

        with Tapestry() as t:
            batch = emit_batch(_config=KnotConfig(id="batch"))
            flag = emit_flag(_config=KnotConfig(id="flag"))
            DaskCompute(batch=batch, return_pandas=flag, _config=KnotConfig(id="sink"))
        result = await t.run(RunRequest())
        out = result.outputs["sink"]
        assert isinstance(out, pd.DataFrame)


class TestValidation(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self, **kwargs: Any) -> DaskCompute:
        class _Src(Source):
            async def process(self, **_: Any) -> DaskDataFrame:
                return _dask_batch()

        with Tapestry():
            src = _Src(_config=KnotConfig(id="src"))
            return DaskCompute(batch=src, _config=KnotConfig(id="sink"), **kwargs)

    async def test_rejects_empty_target_path(self) -> None:
        k = self._make_knot(target_path="path", writer=lambda f, p: None)
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await k.process(
                batch=_dask_batch(),
                target_path="",
                writer=lambda f, p: None,
                writer_kwargs=None,
                return_pandas=False,
            )

    async def test_rejects_target_path_without_writer(self) -> None:
        k = self._make_knot(target_path="/some/path", writer=lambda f, p: None)
        with self.assertRaisesRegex(TypeError, "writer is required"):
            await k.process(
                batch=_dask_batch(),
                target_path="/some/path",
                writer=None,
                writer_kwargs=None,
                return_pandas=False,
            )

    async def test_rejects_return_pandas_with_target_path(self) -> None:
        k = self._make_knot(target_path="/some/path", writer=lambda f, p: None)
        with self.assertRaisesRegex(TypeError, "mutually exclusive"):
            await k.process(
                batch=_dask_batch(),
                target_path="/some/path",
                writer=lambda f, p: None,
                writer_kwargs=None,
                return_pandas=True,
            )


class TestDaskComputeRowCount(unittest.IsolatedAsyncioTestCase):
    async def test_row_count_does_not_materialise_the_frame(self) -> None:
        with Tapestry() as t:
            batch = emit_large_batch(_config=KnotConfig(id="batch"))
            DaskCompute(batch=batch, _config=KnotConfig(id="sink"))
        frame_type = type(dd.from_pandas(pd.DataFrame({"x": [1]}), npartitions=1))
        with patch.object(
            frame_type, "compute", autospec=True, side_effect=frame_type.compute
        ) as compute:
            result = await t.run(RunRequest())
        receipt = result.outputs["sink"]
        assert receipt.row_count == 1000
        assert isinstance(receipt.row_count, int)
        # The frame itself is never computed; only the per-partition lengths are.
        compute.assert_not_called()

    async def test_row_count_of_an_empty_frame_is_zero(self) -> None:
        with Tapestry() as t:
            batch = emit_empty_batch(_config=KnotConfig(id="batch"))
            DaskCompute(batch=batch, _config=KnotConfig(id="sink"))
        result = await t.run(RunRequest())
        assert result.outputs["sink"].row_count == 0
