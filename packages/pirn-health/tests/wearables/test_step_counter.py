"""Unit tests for :class:`StepCounter`."""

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
from pirn_health.wearables.step_counter import StepCounter

_STEP_SIGNAL = HealthSignalPayload(
    metadata=HealthSignalFrame(
        signal_id="steps", channel_count=2, sample_rate_hz=256.0, samples_per_channel=512
    ),
    data=np.random.default_rng(0).standard_normal((2, 512)),
)


class TestConstruction(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_signal(self) -> None:
        inst = object.__new__(StepCounter)
        with self.assertRaisesRegex(TypeError, "HealthSignalPayload"):
            await StepCounter.process(
                inst,
                signal="x",  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the signal type guard
                threshold=0.5,
            )

    async def test_rejects_negative_threshold(self) -> None:
        inst = object.__new__(StepCounter)
        with self.assertRaisesRegex(ValueError, "non-negative"):
            await StepCounter.process(
                inst,
                signal=_STEP_SIGNAL,
                threshold=-0.1,
            )


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_returns_int(self) -> None:
        with Tapestry() as t:
            StepCounter(
                signal=_STEP_SIGNAL,
                threshold=1.0,
                _config=KnotConfig(id="s"),
            )
        result = await t.run(RunRequest())
        out = result.outputs["s"]
        assert isinstance(out, int)


class TestOptionalDependency(unittest.TestCase):
    def test_raises_without_scipy(self) -> None:
        with patch.dict(sys.modules, {"scipy.signal": None}):
            with self.assertRaisesRegex(ImportError, r"pirn-health\[health\]"):
                StepCounter._count_steps(np.zeros((2, 64)), 256.0, 0.5)


class TestThreshold(unittest.TestCase):
    def test_threshold_sets_peak_height_in_standard_deviations(self) -> None:
        seconds = np.arange(0, 10, 0.01)
        magnitude = np.sin(2 * np.pi * 1.5 * seconds)  # 1.5 Hz: 15 peaks in 10 s at 100 Hz
        assert StepCounter._count_steps(magnitude, 100.0, 0.0) == 15
        assert StepCounter._count_steps(magnitude, 100.0, 5.0) == 0
