"""``CoherenceAnalyzer`` — magnitude-squared coherence between channel pairs.

Algorithm:
    1. Receive a HealthSignalPayload, channel_pairs, band_low_hz, and band_high_hz.
    2. Validate types and that band limits are positive with low < high.
    3. For each channel pair, compute magnitude-squared coherence via scipy.signal.coherence.
    4. Average coherence over the specified frequency band.
    5. Return a mapping of channel pair to mean coherence value.

Math:
    $$C_{xy}(f) = \\frac{|P_{xy}(f)|^2}{P_{xx}(f)\\, P_{yy}(f)}$$

References:
    - Welch coherence: https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.coherence.html
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.optional_dependency import OptionalDependency

from pirn_health.types.health_signal_payload import HealthSignalPayload


class CoherenceAnalyzer(Knot):
    """Compute coherence for the supplied channel pairs."""

    def __init__(
        self,
        *,
        signal: Knot | HealthSignalPayload,
        channel_pairs: Knot | Sequence[tuple[str, str]],
        band_low_hz: Knot | float,
        band_high_hz: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            signal=signal,
            channel_pairs=channel_pairs,
            band_low_hz=band_low_hz,
            band_high_hz=band_high_hz,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        signal: HealthSignalPayload,
        channel_pairs: Sequence[tuple[str, str]],
        band_low_hz: float,
        band_high_hz: float,
        **_: Any,
    ) -> Mapping[tuple[str, str], float]:
        """Compute magnitude-squared coherence for each channel pair in the configured frequency band.

        Args:
            signal: The HealthSignalPayload to analyze.
            channel_pairs: Sequence of (channel_a, channel_b) string tuples.
            band_low_hz: Lower frequency bound in Hz (positive).
            band_high_hz: Upper frequency bound in Hz (positive, must exceed band_low_hz).

        Returns:
            A mapping from (channel_a, channel_b) tuples to mean coherence values in the band.

        Raises:
            TypeError: If signal is not HealthSignalPayload, channel_pairs is not list/tuple, or pairs are invalid.
            ValueError: If band limits are non-positive or band_low_hz >= band_high_hz, a
                channel name is not ``ch<index>`` or is out of range, or no frequency bin
                falls inside the band.
        """
        if not isinstance(signal, HealthSignalPayload):
            raise TypeError("CoherenceAnalyzer: signal must be a HealthSignalPayload")
        if not isinstance(channel_pairs, (list, tuple)):
            raise TypeError("CoherenceAnalyzer: channel_pairs must be list/tuple")
        for pair in channel_pairs:
            if (
                not isinstance(pair, tuple)
                or len(pair) != 2
                or not all(isinstance(p, str) for p in pair)
            ):
                raise TypeError("CoherenceAnalyzer: every channel pair must be (str, str)")
        if not isinstance(band_low_hz, (int, float)) or band_low_hz <= 0:
            raise ValueError("CoherenceAnalyzer: band_low_hz must be a positive number")
        if not isinstance(band_high_hz, (int, float)) or band_high_hz <= 0:
            raise ValueError("CoherenceAnalyzer: band_high_hz must be a positive number")
        if float(band_low_hz) >= float(band_high_hz):
            raise ValueError("CoherenceAnalyzer: band_low_hz must be < band_high_hz")

        fs = signal.metadata.sample_rate_hz
        return await asyncio.to_thread(
            self._compute_coherence,
            signal.data,
            channel_pairs,
            fs,
            float(band_low_hz),
            float(band_high_hz),
        )

    @staticmethod
    def _band_coherence(
        channel_x: np.ndarray, channel_y: np.ndarray, fs: float, low: float, high: float
    ) -> float:
        signal = OptionalDependency.require("scipy.signal", extra="health", package="pirn-health")
        freqs: np.ndarray
        cxy: np.ndarray
        freqs, cxy = signal.coherence(channel_x, channel_y, fs=fs)
        mask = (freqs >= low) & (freqs <= high)
        if not mask.any():
            raise ValueError(
                f"CoherenceAnalyzer: no frequency bins fall inside {low}-{high} Hz at {fs} Hz"
            )
        return float(np.mean(cxy[mask]))

    @staticmethod
    def _channel_index(name: str, n_channels: int) -> int:
        if not name.startswith("ch") or not name[2:].isdigit():
            raise ValueError(f"CoherenceAnalyzer: channel name {name!r} must look like 'ch<index>'")
        idx = int(name[2:])
        if idx >= n_channels:
            raise ValueError(
                f"CoherenceAnalyzer: channel {name!r} is out of range for {n_channels} channels"
            )
        return idx

    @staticmethod
    def _compute_coherence(
        data: np.ndarray,
        channel_pairs: Sequence[tuple[str, str]],
        fs: float,
        low: float,
        high: float,
    ) -> dict[tuple[str, str], float]:
        n_channels = data.shape[0] if data.ndim > 1 else 1
        result: dict[tuple[str, str], float] = {}
        for pair in channel_pairs:
            idx_a = CoherenceAnalyzer._channel_index(pair[0], n_channels)
            idx_b = CoherenceAnalyzer._channel_index(pair[1], n_channels)
            if data.ndim > 1:
                channel_a = data[idx_a]
                channel_b = data[idx_b]
            else:
                channel_a = data
                channel_b = data
            result[pair] = CoherenceAnalyzer._band_coherence(channel_a, channel_b, fs, low, high)
        return result
