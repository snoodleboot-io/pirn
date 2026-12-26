"""``CorrelationDimensionEstimator`` — Grassberger-Procaccia dimension.

Algorithm:
    1. Receive the input signal frame, embedding_dim, radius_min, and radius_max.
    2. Validate embedding_dim (positive integer), radius_min (positive), and
       radius_max (greater than radius_min).
    3. Embed the time series in m-dimensional delay space using Takens' theorem.
    4. For each radius r in [radius_min, radius_max], count pairs of embedded
       points closer than r (the correlation integral C(r)).
    5. Estimate the correlation dimension as the slope of log(C(r)) vs. log(r)
       in the scaling region.
    6. Repeat independently for each channel and return a FeaturePayload with
       one correlation dimension per channel.

Math:
    Correlation integral:

    $$C(r) = \\lim_{N \\to \\infty} \\frac{2}{N(N-1)} \\sum_{i < j} \\Theta(r - \\|x_i - x_j\\|)$$

    Correlation dimension:

    $$D_2 = \\lim_{r \\to 0} \\frac{\\log C(r)}{\\log r}$$

References:
    - Grassberger, P. & Procaccia, I. (1983). "Measuring the strangeness of strange attractors."
      Physica D, 9(1-2), 189-208.
    - nolds library: https://github.com/CSchoel/nolds
"""

from __future__ import annotations

import asyncio
from typing import Any, ClassVar

import numpy as np
from numpy.typing import NDArray
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_signal.nonlinear._delay_embedding import DelayEmbedding
from pirn_signal.types.feature_frame import FeatureFrame
from pirn_signal.types.feature_payload import FeaturePayload
from pirn_signal.types.signal_payload import SignalPayload


class CorrelationDimensionEstimator(Knot):
    """Correlation-dimension estimator (Grassberger-Procaccia)."""

    _block_elements: ClassVar[int] = 1 << 22

    def __init__(
        self,
        *,
        signal: Knot,
        embedding_dim: Knot | int,
        radius_min: Knot | float,
        radius_max: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            signal=signal,
            embedding_dim=embedding_dim,
            radius_min=radius_min,
            radius_max=radius_max,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        signal: SignalPayload,
        embedding_dim: int,
        radius_min: float,
        radius_max: float,
        **_: Any,
    ) -> FeaturePayload:
        """Estimate the Grassberger-Procaccia correlation dimension from the signal.

        Args:
            signal: Signal payload to estimate the correlation dimension from.
            embedding_dim: Embedding dimension for phase-space reconstruction (positive integer).
            radius_min: Smallest radius of the fitted scaling region (positive float);
                the log-log slope is fitted over [radius_min, radius_max].
            radius_max: Maximum radius for correlation integral (must exceed radius_min).

        Returns:
            FeaturePayload with one ``correlation_dimension`` value per channel.

        Raises:
            ValueError: If embedding_dim, radius_min, or radius_max are invalid.
        """
        if not isinstance(embedding_dim, int) or embedding_dim <= 0:
            raise ValueError(
                "CorrelationDimensionEstimator: embedding_dim must be a positive integer"
            )
        if not isinstance(radius_min, (int, float)) or radius_min <= 0:
            raise ValueError("CorrelationDimensionEstimator: radius_min must be positive")
        if not isinstance(radius_max, (int, float)) or radius_max <= radius_min:
            raise ValueError("CorrelationDimensionEstimator: radius_max must exceed radius_min")
        channels = np.atleast_2d(signal.data).astype(float)
        dims = await asyncio.gather(
            *(
                asyncio.to_thread(
                    CorrelationDimensionEstimator._corr_dim,
                    channel,
                    embedding_dim,
                    float(radius_min),
                    float(radius_max),
                )
                for channel in channels
            )
        )
        return FeaturePayload(
            metadata=FeatureFrame(
                signal_id=f"{signal.metadata.signal_id}:correlation-dimension",
                channel_count=channels.shape[0],
                feature_names=("correlation_dimension",),
            ),
            data=np.asarray(dims).reshape(channels.shape[0], 1),
        )

    @staticmethod
    def _corr_dim(
        signal_array: NDArray[np.float64], embedding_dim: int, r_min: float, r_max: float
    ) -> float:
        """Correlation dimension via the Grassberger-Procaccia algorithm.

        The scaling slope is fitted over the radii the caller asked for,
        ``[r_min, r_max]``. Replacing ``r_min`` with the smallest non-zero pairwise
        distance — as this method used to — fits the slope through the noise floor of
        the attractor, where the correlation integral counts a handful of pairs and
        the log-log curve has no scaling region at all.
        """
        embedded = DelayEmbedding.embed(signal_array, embedding_dim)
        n_pts = len(embedded)
        if n_pts < 4:
            return 0.0
        n_pairs = n_pts * (n_pts - 1) // 2
        radii: NDArray[np.float64] = np.logspace(float(np.log10(r_min)), float(np.log10(r_max)), 20)
        # Pairwise distances (upper triangle only) are never materialised in full: each block of
        # rows is compared with the whole embedding, its upper-triangle distances are sorted, and
        # the count of pairs closer than each radius is read off with a binary search.
        pair_counts = np.zeros(len(radii), dtype=np.int64)
        block_rows = max(
            1, CorrelationDimensionEstimator._block_elements // (n_pts * embedded.shape[1])
        )
        column_index = np.arange(n_pts)
        for start in range(0, n_pts, block_rows):
            block = embedded[start : start + block_rows]
            separation = block[:, None, :] - embedded[None, :, :]
            block_dists = np.sqrt(np.sum(separation * separation, axis=2))
            upper = column_index[None, :] > (start + np.arange(len(block)))[:, None]
            pair_counts += np.searchsorted(np.sort(block_dists[upper]), radii, side="left")
        log_r: list[float] = []
        log_c: list[float] = []
        for radius, within_count in zip(radii.tolist(), pair_counts.tolist(), strict=True):
            correlation_integral = float(within_count) / n_pairs
            if correlation_integral > 0:
                log_r.append(float(np.log(radius)))
                log_c.append(float(np.log(correlation_integral)))
        if len(log_r) < 2:
            return 0.0
        coeffs = np.polyfit(log_r, log_c, 1)
        return float(max(0.0, coeffs[0]))
