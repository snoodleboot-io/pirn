"""Unit tests for :class:`EegBandpassFilter`."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from unittest.mock import patch

if importlib.util.find_spec("scipy") is None:
    raise unittest.SkipTest("scipy not installed")

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_health.eeg_meg.eeg_bandpass_filter import EegBandpassFilter
from pirn_health.types.health_signal_frame import HealthSignalFrame
from pirn_health.types.health_signal_payload import HealthSignalPayload

_CFG = KnotConfig(id="b")
_SIGNAL = HealthSignalPayload(
    metadata=HealthSignalFrame(
        signal_id="s", channel_count=2, sample_rate_hz=256.0, samples_per_channel=512
    ),
    data=np.random.default_rng(0).standard_normal((2, 512)),
)
_KNOT = EegBandpassFilter(signal=_SIGNAL, low_hz=1.0, high_hz=40.0, _config=_CFG)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_signal(self) -> None:
        with self.assertRaisesRegex(TypeError, "HealthSignalPayload"):
            await _KNOT.process(signal="x", low_hz=1.0, high_hz=40.0)  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the signal type guard

    async def test_rejects_non_positive_low(self) -> None:
        with self.assertRaisesRegex(ValueError, "low_hz"):
            await _KNOT.process(signal=_SIGNAL, low_hz=0.0, high_hz=40.0)

    async def test_rejects_low_ge_high(self) -> None:
        with self.assertRaisesRegex(ValueError, "<"):
            await _KNOT.process(signal=_SIGNAL, low_hz=40.0, high_hz=10.0)

    async def test_returns_signal_payload(self) -> None:
        out = await _KNOT.process(signal=_SIGNAL, low_hz=1.0, high_hz=40.0)
        assert isinstance(out, HealthSignalPayload)

    async def test_raises_install_hint_without_sdk(self) -> None:
        with patch.dict(sys.modules, {"scipy.signal": None}):
            with self.assertRaisesRegex(ImportError, r"pirn-health\[health\]"):
                await _KNOT.process(signal=_SIGNAL, low_hz=1.0, high_hz=40.0)
