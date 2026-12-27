"""``SSADecomposer`` — singular spectrum analysis.

Algorithm:
    1. Receive the input signal frame, embedding_dim, and component_count.
    2. Validate embedding_dim (integer > 1), component_count (positive integer,
       must not exceed embedding_dim).
    3. Embed the signal into a trajectory matrix of shape (embedding_dim x K)
       where K = N - embedding_dim + 1.
    4. Compute the SVD of the trajectory matrix; retain the top component_count
       singular triplets.
    5. Reconstruct each component via diagonal averaging (anti-diagonal means).
    6. Return a SourcePayload with the reconstructed SSA components.

Math:
    Trajectory matrix:

    $$\\mathbf{X} = [X_1, X_2, \\ldots, X_K], \\quad X_i = [x_i, x_{i+1}, \\ldots, x_{i+L-1}]^T$$

    SVD decomposition:

    $$\\mathbf{X} = \\sum_{k=1}^{d} \\sigma_k U_k V_k^T$$

References:
    - Golyandina, N., Nekrutkin, V. & Zhigljavsky, A. (2001). "Analysis of Time Series Structure:
      SSA and Related Techniques." CRC Press.
    - pyts SSA: https://pyts.readthedocs.io/en/stable/generated/pyts.decomposition.SingularSpectrumAnalysis.html
"""

from __future__ import annotations

import asyncio
from typing import Any

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_signal.types.signal_payload import SignalPayload
from pirn_signal.types.source_frame import SourceFrame
from pirn_signal.types.source_payload import SourcePayload


class SSADecomposer(Knot):
    """Singular spectrum analysis (trajectory-matrix SVD decomposition).

    Production needs an SSA library (``pyts``, ``hctsa-py``) or a
    hand-rolled SVD implementation.
    """

    def __init__(
        self,
        *,
        signal: Knot,
        embedding_dim: Knot | int,
        component_count: Knot | int,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            signal=signal,
            embedding_dim=embedding_dim,
            component_count=component_count,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        signal: SignalPayload,
        embedding_dim: int,
        component_count: int,
        **_: Any,
    ) -> SourcePayload:
        """Decompose the signal via trajectory-matrix SVD and return a SourcePayload of SSA components.

        Args:
            signal: Time series signal to decompose using singular spectrum analysis.
            embedding_dim: Trajectory matrix window length (integer > 1).
            component_count: Number of SSA components to reconstruct (positive integer,
                must not exceed embedding_dim).

        Returns:
            SourcePayload with ``source_count`` equal to ``component_count`` per channel and the
            embedding-matrix shape.

        Raises:
            ValueError: If embedding_dim or component_count are invalid.
        """
        if not isinstance(embedding_dim, int) or embedding_dim <= 1:
            raise ValueError("SSADecomposer: embedding_dim must be an integer > 1")
        if not isinstance(component_count, int) or component_count <= 0:
            raise ValueError("SSADecomposer: component_count must be a positive integer")
        if component_count > embedding_dim:
            raise ValueError("SSADecomposer: component_count must not exceed embedding_dim")
        components = await asyncio.to_thread(
            SSADecomposer._run_ssa, signal.data, embedding_dim, component_count
        )
        return SourcePayload(
            metadata=SourceFrame(
                signal_id=f"{signal.metadata.signal_id}:ssa",
                source_count=component_count,
                mixing_matrix_shape=(embedding_dim, component_count),
            ),
            data=np.asarray(components),
        )

    @staticmethod
    def _ssa(signal_array: np.ndarray, window_length: int, source_count: int) -> np.ndarray:
        signal_length = len(signal_array)
        column_count = signal_length - window_length + 1
        trajectory = sliding_window_view(signal_array, window_length)[:column_count].T
        sv_u, sv_s, sv_vt = np.linalg.svd(trajectory, full_matrices=False)
        count = min(source_count, len(sv_s))
        # Averaging the rank-1 matrix s * u v^T along its anti-diagonals is a convolution:
        # the anti-diagonal sums of an outer product are np.convolve(u, v).
        antidiag_counts = np.convolve(np.ones(window_length), np.ones(column_count))
        components = np.zeros((count, signal_length))
        for component_idx in range(count):
            antidiag_sums = np.convolve(sv_u[:, component_idx], sv_vt[component_idx])
            components[component_idx] = sv_s[component_idx] * antidiag_sums / antidiag_counts
        return components

    @staticmethod
    def _run_ssa(data: np.ndarray, window_length: int, source_count: int) -> np.ndarray:
        if data.ndim == 1:
            return SSADecomposer._ssa(data, window_length, source_count)
        channel_components = [
            SSADecomposer._ssa(data[ch], window_length, source_count) for ch in range(data.shape[0])
        ]
        return np.concatenate(channel_components, axis=0)
