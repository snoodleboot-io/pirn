"""Unit tests for :class:`ECGRPeakDetector`."""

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
from pirn_health.wearables.ecg_r_peak_detector import (
    ECGRPeakDetector,
)

_ECG_SIGNAL = HealthSignalPayload(
    metadata=HealthSignalFrame(
        signal_id="ecg", channel_count=1, sample_rate_hz=360.0, samples_per_channel=1024
    ),
    data=np.random.default_rng(0).standard_normal((1, 1024)),
)


class TestConstruction(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_signal(self) -> None:
        inst = object.__new__(ECGRPeakDetector)
        with self.assertRaisesRegex(TypeError, "HealthSignalPayload"):
            await ECGRPeakDetector.process(
                inst,
                signal="x",  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the signal type guard
                method="pan_tompkins",
            )

    async def test_rejects_invalid_method(self) -> None:
        inst = object.__new__(ECGRPeakDetector)
        with self.assertRaisesRegex(ValueError, "method"):
            await ECGRPeakDetector.process(
                inst,
                signal=_ECG_SIGNAL,
                method="bogus",
            )


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_returns_indices_tuple(self) -> None:
        with Tapestry() as t:
            ECGRPeakDetector(
                signal=_ECG_SIGNAL,
                method="pan_tompkins",
                _config=KnotConfig(id="d"),
            )
        result = await t.run(RunRequest())
        out = result.outputs["d"]
        assert isinstance(out, tuple)


class TestOptionalDependency(unittest.TestCase):
    def test_raises_without_scipy(self) -> None:
        with patch.dict(sys.modules, {"scipy.signal": None}):
            with self.assertRaisesRegex(ImportError, r"pirn-health\[health\]"):
                ECGRPeakDetector._pan_tompkins(np.zeros(64), 360.0)


class TestUnimplementedMethods(unittest.IsolatedAsyncioTestCase):
    async def test_other_detectors_raise_not_implemented(self) -> None:
        inst = object.__new__(ECGRPeakDetector)
        for method in ("neurokit", "elgendi"):
            with self.subTest(method=method):
                with self.assertRaisesRegex(NotImplementedError, "ECGRPeakDetector"):
                    await ECGRPeakDetector.process(inst, signal=_ECG_SIGNAL, method=method)
