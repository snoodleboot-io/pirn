"""Unit tests for :class:`PowerSpectrumEstimator`."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from unittest.mock import patch

if importlib.util.find_spec("scipy") is None:
    raise unittest.SkipTest("scipy not installed")

from collections.abc import Mapping

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_health.eeg_meg.power_spectrum_estimator import (
    PowerSpectrumEstimator,
)
from pirn_health.types.health_signal_frame import HealthSignalFrame
from pirn_health.types.health_signal_payload import HealthSignalPayload

_CFG = KnotConfig(id="p")
_SIGNAL = HealthSignalPayload(
    metadata=HealthSignalFrame(
        signal_id="s", channel_count=2, sample_rate_hz=256.0, samples_per_channel=512
    ),
    data=np.random.default_rng(0).standard_normal((2, 512)),
)
_KNOT = PowerSpectrumEstimator(signal=_SIGNAL, method="welch", _config=_CFG)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_signal(self) -> None:
        with self.assertRaisesRegex(TypeError, "HealthSignalPayload"):
            await _KNOT.process(signal="x", method="welch")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the signal type guard

    async def test_rejects_invalid_method(self) -> None:
        with self.assertRaisesRegex(ValueError, "method"):
            await _KNOT.process(signal=_SIGNAL, method="bogus")

    async def test_returns_band_mapping(self) -> None:
        out = await _KNOT.process(signal=_SIGNAL, method="welch")
        assert isinstance(out, Mapping)
        assert "alpha" in out

    async def test_raises_install_hint_without_sdk(self) -> None:
        with patch.dict(sys.modules, {"scipy.signal": None}):
            with self.assertRaisesRegex(ImportError, r"pirn-health\[health\]"):
                await _KNOT.process(signal=_SIGNAL, method="welch")


class TestUnimplementedMethods(unittest.IsolatedAsyncioTestCase):
    async def test_multitaper_raises_not_implemented(self) -> None:
        with self.assertRaisesRegex(NotImplementedError, "PowerSpectrumEstimator"):
            await _KNOT.process(signal=_SIGNAL, method="multitaper")
