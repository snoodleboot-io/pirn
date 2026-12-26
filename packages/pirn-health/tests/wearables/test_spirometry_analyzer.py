"""Unit tests for :class:`SpirometryAnalyzer`."""

from __future__ import annotations

import unittest
from collections.abc import Mapping

import pytest
from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_health.wearables.spirometry_analyzer import (
    SpirometryAnalyzer,
)


class TestConstruction(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_sequence(self) -> None:
        inst = object.__new__(SpirometryAnalyzer)
        with self.assertRaisesRegex(TypeError, "flow_l_per_sec"):
            await SpirometryAnalyzer.process(
                inst,
                flow_l_per_sec=42,  # pyright: ignore[reportArgumentType]  # scalar where a sequence is required on purpose
                sample_rate_hz=100.0,
            )

    async def test_rejects_non_numeric_flow(self) -> None:
        inst = object.__new__(SpirometryAnalyzer)
        with self.assertRaisesRegex(TypeError, "numeric"):
            await SpirometryAnalyzer.process(
                inst,
                flow_l_per_sec=["x"],  # pyright: ignore[reportArgumentType]  # string on purpose: exercises the numeric type check
                sample_rate_hz=100.0,
            )

    async def test_rejects_non_positive_rate(self) -> None:
        inst = object.__new__(SpirometryAnalyzer)
        with self.assertRaisesRegex(ValueError, "positive"):
            await SpirometryAnalyzer.process(
                inst,
                flow_l_per_sec=[],
                sample_rate_hz=0.0,
            )


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_returns_metric_mapping(self) -> None:
        with Tapestry() as t:
            SpirometryAnalyzer(
                flow_l_per_sec=[1.0] * 100,
                sample_rate_hz=100.0,
                _config=KnotConfig(id="s"),
            )
        result = await t.run(RunRequest())
        out = result.outputs["s"]
        assert isinstance(out, Mapping)
        assert out["fvc"] == pytest.approx(1.0)
        assert out["fev1"] == pytest.approx(1.0)
        assert out["fev1_fvc_ratio"] == pytest.approx(1.0)
        assert out["pef"] == 1.0
        assert "predicted_fvc_pct" not in out

    async def test_rejects_empty_trace(self) -> None:
        inst = object.__new__(SpirometryAnalyzer)
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await SpirometryAnalyzer.process(inst, flow_l_per_sec=[], sample_rate_hz=100.0)

    async def test_rejects_trace_shorter_than_one_second(self) -> None:
        inst = object.__new__(SpirometryAnalyzer)
        with self.assertRaisesRegex(ValueError, "one second"):
            await SpirometryAnalyzer.process(
                inst, flow_l_per_sec=[1.0, 2.0, 3.0], sample_rate_hz=100.0
            )
