"""Unit tests for :class:`GlucoseMonitorProcessor`."""

from __future__ import annotations

import unittest
from collections.abc import Mapping

import pytest
from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_health.wearables.glucose_monitor_processor import (
    GlucoseMonitorProcessor,
)


class TestConstruction(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_sequence(self) -> None:
        inst = object.__new__(GlucoseMonitorProcessor)
        with self.assertRaisesRegex(TypeError, "readings"):
            await GlucoseMonitorProcessor.process(
                inst,
                readings=42,  # pyright: ignore[reportArgumentType]  # scalar where a sequence is required on purpose
                target_low_mg_dl=70.0,
                target_high_mg_dl=180.0,
            )

    async def test_rejects_non_mapping_reading(self) -> None:
        inst = object.__new__(GlucoseMonitorProcessor)
        with self.assertRaisesRegex(TypeError, "reading"):
            await GlucoseMonitorProcessor.process(
                inst,
                readings=["x"],  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the mapping type check
                target_low_mg_dl=70.0,
                target_high_mg_dl=180.0,
            )

    async def test_rejects_low_ge_high(self) -> None:
        inst = object.__new__(GlucoseMonitorProcessor)
        with self.assertRaisesRegex(ValueError, "<"):
            await GlucoseMonitorProcessor.process(
                inst,
                readings=[],
                target_low_mg_dl=180.0,
                target_high_mg_dl=70.0,
            )


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_returns_metric_mapping(self) -> None:
        with Tapestry() as t:
            GlucoseMonitorProcessor(
                readings=[
                    {"glucose_mg_dl": 60.0},
                    {"glucose_mg_dl": 100.0},
                    {"glucose_mg_dl": 200.0},
                ],
                target_low_mg_dl=70.0,
                target_high_mg_dl=180.0,
                _config=KnotConfig(id="g"),
            )
        result = await t.run(RunRequest())
        out = result.outputs["g"]
        assert isinstance(out, Mapping)
        assert out["mean_glucose"] == 120.0
        assert out["time_in_range_pct"] == pytest.approx(100.0 / 3.0)
        assert out["time_below_range_pct"] == pytest.approx(100.0 / 3.0)
        assert out["time_above_range_pct"] == pytest.approx(100.0 / 3.0)

    async def test_rejects_readings_without_glucose_values(self) -> None:
        inst = object.__new__(GlucoseMonitorProcessor)
        with self.assertRaisesRegex(ValueError, "glucose_mg_dl"):
            await GlucoseMonitorProcessor.process(
                inst,
                readings=[{"value": 100.0}],
                target_low_mg_dl=70.0,
                target_high_mg_dl=180.0,
            )
