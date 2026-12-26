"""Unit tests for :class:`CoherenceAnalyzer`."""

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

from pirn_health.eeg_meg.coherence_analyzer import CoherenceAnalyzer
from pirn_health.types.health_signal_frame import HealthSignalFrame
from pirn_health.types.health_signal_payload import HealthSignalPayload

_CFG = KnotConfig(id="c")
_SIGNAL = HealthSignalPayload(
    metadata=HealthSignalFrame(
        signal_id="s", channel_count=2, sample_rate_hz=256.0, samples_per_channel=512
    ),
    data=np.random.default_rng(0).standard_normal((2, 512)),
)
_KNOT = CoherenceAnalyzer(
    signal=_SIGNAL, channel_pairs=[("ch0", "ch1")], band_low_hz=1.0, band_high_hz=10.0, _config=_CFG
)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_signal(self) -> None:
        with self.assertRaisesRegex(TypeError, "HealthSignalPayload"):
            await _KNOT.process(signal="x", channel_pairs=[], band_low_hz=1.0, band_high_hz=10.0)  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the signal type guard

    async def test_rejects_non_sequence_pairs(self) -> None:
        with self.assertRaisesRegex(TypeError, "channel_pairs"):
            await _KNOT.process(
                signal=_SIGNAL, channel_pairs=42, band_low_hz=1.0, band_high_hz=10.0
            )

    async def test_rejects_invalid_pair(self) -> None:
        with self.assertRaisesRegex(TypeError, r"\(str, str\)"):
            await _KNOT.process(
                signal=_SIGNAL, channel_pairs=[(1, 2)], band_low_hz=1.0, band_high_hz=10.0
            )

    async def test_rejects_low_ge_high(self) -> None:
        with self.assertRaisesRegex(ValueError, "<"):
            await _KNOT.process(
                signal=_SIGNAL, channel_pairs=[], band_low_hz=10.0, band_high_hz=10.0
            )

    async def test_returns_per_pair_mapping(self) -> None:
        out = await _KNOT.process(
            signal=_SIGNAL,
            channel_pairs=[("ch0", "ch1")],
            band_low_hz=8.0,
            band_high_hz=13.0,
        )
        assert isinstance(out, Mapping)
        assert ("ch0", "ch1") in out

    async def test_raises_install_hint_without_sdk(self) -> None:
        with patch.dict(sys.modules, {"scipy.signal": None}):
            with self.assertRaisesRegex(ImportError, r"pirn-health\[health\]"):
                await _KNOT.process(
                    signal=_SIGNAL,
                    channel_pairs=[("ch0", "ch1")],
                    band_low_hz=8.0,
                    band_high_hz=13.0,
                )


class TestChannelAndBandErrors(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_unparseable_channel_name(self) -> None:
        with self.assertRaisesRegex(ValueError, "ch<index>"):
            await _KNOT.process(
                signal=_SIGNAL,
                channel_pairs=[("Fz", "ch1")],
                band_low_hz=8.0,
                band_high_hz=13.0,
            )

    async def test_rejects_out_of_range_channel(self) -> None:
        with self.assertRaisesRegex(ValueError, "out of range"):
            await _KNOT.process(
                signal=_SIGNAL,
                channel_pairs=[("ch0", "ch7")],
                band_low_hz=8.0,
                band_high_hz=13.0,
            )

    async def test_rejects_band_with_no_frequency_bins(self) -> None:
        with self.assertRaisesRegex(ValueError, "no frequency bins"):
            await _KNOT.process(
                signal=_SIGNAL,
                channel_pairs=[("ch0", "ch1")],
                band_low_hz=100.5,
                band_high_hz=100.6,
            )
