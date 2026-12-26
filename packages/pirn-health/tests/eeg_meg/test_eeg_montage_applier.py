"""Unit tests for :class:`EEGMontageApplier`."""

from __future__ import annotations

import unittest

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_health.eeg_meg.eeg_montage_applier import EEGMontageApplier
from pirn_health.types.health_signal_frame import HealthSignalFrame
from pirn_health.types.health_signal_payload import HealthSignalPayload

_CFG = KnotConfig(id="ma")
_SIGNAL = HealthSignalPayload(
    metadata=HealthSignalFrame(
        signal_id="s", channel_count=2, sample_rate_hz=256.0, samples_per_channel=512
    ),
    data=np.random.default_rng(0).standard_normal((2, 512)),
)
_KNOT = EEGMontageApplier(
    signal=_SIGNAL, montage_name="standard_1020", reference="average", _config=_CFG
)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_signal(self) -> None:
        with self.assertRaisesRegex(TypeError, "HealthSignalPayload"):
            await _KNOT.process(
                signal="not-a-signal", montage_name="standard_1020", reference="average"
            )

    async def test_rejects_empty_montage_name(self) -> None:
        with self.assertRaisesRegex(ValueError, "montage_name"):
            await _KNOT.process(signal=_SIGNAL, montage_name="", reference="average")

    async def test_rejects_invalid_reference(self) -> None:
        with self.assertRaisesRegex(ValueError, "reference"):
            await _KNOT.process(signal=_SIGNAL, montage_name="standard_1020", reference="unknown")

    async def test_raises_not_implemented_for_valid_input(self) -> None:
        with self.assertRaisesRegex(NotImplementedError, "EEGMontageApplier"):
            await _KNOT.process(signal=_SIGNAL, montage_name="standard_1020", reference="average")
