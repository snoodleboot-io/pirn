"""Unit tests for :class:`TimeFrequencyDecomposer`."""

from __future__ import annotations

import unittest
from collections.abc import Mapping

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_health.eeg_meg.time_frequency_decomposer import (
    TimeFrequencyDecomposer,
)
from pirn_health.types.health_signal_frame import HealthSignalFrame
from pirn_health.types.health_signal_payload import HealthSignalPayload

_CFG = KnotConfig(id="t")
_SIGNAL = HealthSignalPayload(
    metadata=HealthSignalFrame(
        signal_id="s", channel_count=2, sample_rate_hz=256.0, samples_per_channel=512
    ),
    data=np.random.default_rng(0).standard_normal((2, 512)),
)
_KNOT = TimeFrequencyDecomposer(
    signal=_SIGNAL, frequencies_hz=[10.0], method="morlet", _config=_CFG
)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_signal(self) -> None:
        with self.assertRaisesRegex(TypeError, "HealthSignalPayload"):
            await _KNOT.process(signal="x", frequencies_hz=[10.0], method="morlet")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the signal type guard

    async def test_rejects_non_sequence(self) -> None:
        with self.assertRaisesRegex(TypeError, "frequencies_hz"):
            await _KNOT.process(signal=_SIGNAL, frequencies_hz=42, method="morlet")  # pyright: ignore[reportArgumentType]  # scalar where a sequence is required on purpose

    async def test_rejects_non_positive_freq(self) -> None:
        with self.assertRaisesRegex(ValueError, "positive"):
            await _KNOT.process(signal=_SIGNAL, frequencies_hz=[0.0], method="morlet")

    async def test_rejects_invalid_method(self) -> None:
        with self.assertRaisesRegex(ValueError, "method"):
            await _KNOT.process(signal=_SIGNAL, frequencies_hz=[10.0], method="bogus")

    async def test_returns_per_freq_mapping(self) -> None:
        out = await _KNOT.process(signal=_SIGNAL, frequencies_hz=[8.0, 12.0], method="morlet")
        assert isinstance(out, Mapping)
        assert 8.0 in out


class TestUnimplementedMethods(unittest.IsolatedAsyncioTestCase):
    async def test_other_methods_raise_not_implemented(self) -> None:
        for method in ("multitaper", "stockwell"):
            with self.subTest(method=method):
                with self.assertRaisesRegex(NotImplementedError, "TimeFrequencyDecomposer"):
                    await _KNOT.process(signal=_SIGNAL, frequencies_hz=[10.0], method=method)
