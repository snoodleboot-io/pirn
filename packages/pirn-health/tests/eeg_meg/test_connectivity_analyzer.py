"""Unit tests for :class:`ConnectivityAnalyzer`."""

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

from pirn_health.eeg_meg.connectivity_analyzer import (
    ConnectivityAnalyzer,
)
from pirn_health.types.health_signal_frame import HealthSignalFrame
from pirn_health.types.health_signal_payload import HealthSignalPayload

_CFG = KnotConfig(id="c")
_SIGNAL = HealthSignalPayload(
    metadata=HealthSignalFrame(
        signal_id="s", channel_count=2, sample_rate_hz=256.0, samples_per_channel=512
    ),
    data=np.random.default_rng(0).standard_normal((2, 512)),
)
_KNOT = ConnectivityAnalyzer(signal=_SIGNAL, channel_names=[], method="plv", _config=_CFG)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_signal(self) -> None:
        with self.assertRaisesRegex(TypeError, "HealthSignalPayload"):
            await _KNOT.process(signal="x", channel_names=[], method="plv")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the signal type guard

    async def test_rejects_non_sequence(self) -> None:
        with self.assertRaisesRegex(TypeError, "channel_names"):
            await _KNOT.process(signal=_SIGNAL, channel_names=42, method="plv")  # pyright: ignore[reportArgumentType]  # scalar where a sequence is required on purpose

    async def test_rejects_invalid_method(self) -> None:
        with self.assertRaisesRegex(ValueError, "method"):
            await _KNOT.process(signal=_SIGNAL, channel_names=[], method="bogus")

    async def test_returns_matrix(self) -> None:
        out = await _KNOT.process(signal=_SIGNAL, channel_names=["ch0", "ch1"], method="plv")
        assert isinstance(out, Mapping)
        assert "ch0" in out

    async def test_raises_install_hint_without_sdk(self) -> None:
        with patch.dict(sys.modules, {"scipy.signal": None}):
            with self.assertRaisesRegex(ImportError, r"pirn-health\[health\]"):
                await _KNOT.process(signal=_SIGNAL, channel_names=["ch0", "ch1"], method="plv")


class TestUnimplementedAndMissing(unittest.IsolatedAsyncioTestCase):
    async def test_other_methods_raise_not_implemented(self) -> None:
        for method in ("coherence", "wpli"):
            with self.subTest(method=method):
                with self.assertRaisesRegex(NotImplementedError, "ConnectivityAnalyzer"):
                    await _KNOT.process(signal=_SIGNAL, channel_names=["ch0", "ch1"], method=method)

    async def test_channel_without_signal_row_raises(self) -> None:
        with self.assertRaisesRegex(ValueError, "not both present"):
            await _KNOT.process(signal=_SIGNAL, channel_names=["ch0", "ch1", "ch2"], method="plv")
