"""Unit tests for :class:`SleepStager`."""

from __future__ import annotations

import importlib.util
import sys
import unittest

if importlib.util.find_spec("scipy") is None:
    raise unittest.SkipTest("scipy not installed")

from unittest.mock import patch

import numpy as np
from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_health.types.health_signal_frame import HealthSignalFrame
from pirn_health.types.health_signal_payload import HealthSignalPayload
from pirn_health.wearables.sleep_stager import SleepStager

_SLEEP_SIGNAL = HealthSignalPayload(
    metadata=HealthSignalFrame(
        signal_id="sleep", channel_count=2, sample_rate_hz=256.0, samples_per_channel=512
    ),
    data=np.random.default_rng(0).standard_normal((2, 512)),
)


class TestConstruction(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_signal(self) -> None:
        inst = object.__new__(SleepStager)
        with self.assertRaisesRegex(TypeError, "HealthSignalPayload"):
            await SleepStager.process(
                inst,
                signal="x",  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the signal type guard
                epoch_length_sec=30.0,
            )

    async def test_rejects_non_numeric(self) -> None:
        inst = object.__new__(SleepStager)
        with self.assertRaisesRegex(TypeError, "epoch_length_sec"):
            await SleepStager.process(
                inst,
                signal=_SLEEP_SIGNAL,
                epoch_length_sec="x",  # pyright: ignore[reportArgumentType]  # string on purpose: exercises the numeric type check
            )

    async def test_rejects_non_positive(self) -> None:
        inst = object.__new__(SleepStager)
        with self.assertRaisesRegex(ValueError, "positive"):
            await SleepStager.process(
                inst,
                signal=_SLEEP_SIGNAL,
                epoch_length_sec=0.0,
            )


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_returns_stages_tuple(self) -> None:
        with Tapestry() as t:
            SleepStager(
                signal=HealthSignalPayload(
                    metadata=HealthSignalFrame(
                        signal_id="s",
                        channel_count=2,
                        sample_rate_hz=256.0,
                        samples_per_channel=512,
                    ),
                    data=np.random.default_rng(0).standard_normal((2, 512)),
                ),
                epoch_length_sec=30.0,
                _config=KnotConfig(id="s"),
            )
        result = await t.run(RunRequest())
        out = result.outputs["s"]
        assert isinstance(out, tuple)
        assert all(isinstance(x, str) for x in out)


class TestOptionalDependency(unittest.TestCase):
    def test_raises_without_scipy(self) -> None:
        with patch.dict(sys.modules, {"scipy.signal": None}):
            with self.assertRaisesRegex(ImportError, r"pirn-health\[health\]"):
                SleepStager._band_power(np.zeros(64), 256.0, 0.5, 4.0)
