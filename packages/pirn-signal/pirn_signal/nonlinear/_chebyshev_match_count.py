"""``ChebyshevMatchCount`` — blocked Chebyshev template-match counter (private, not a Knot).

Shared by :class:`SampleEntropy` and :class:`EntropyEstimator` (approximate entropy). It
replaces a Python double loop over template pairs with broadcast Chebyshev distances
computed a block of templates at a time, so peak memory stays bounded at
``_block_elements`` floats regardless of the signal length.
"""

from __future__ import annotations

from typing import ClassVar

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from numpy.typing import NDArray


class ChebyshevMatchCount:
    """Per-template counts of Chebyshev-close templates."""

    _block_elements: ClassVar[int] = 1 << 22

    @staticmethod
    def per_template(
        signal_array: NDArray[np.float64],
        m_val: int,
        n_templates: int,
        tolerance: float,
        *,
        inclusive: bool,
        exclude_self: bool,
    ) -> NDArray[np.int64]:
        """Count, for each of the first ``n_templates`` length-``m_val`` templates, its matches.

        Args:
            signal_array: One-dimensional signal.
            m_val: Template length.
            n_templates: Number of templates (windows) taken from the start of the signal.
            tolerance: Chebyshev distance threshold.
            inclusive: ``True`` to match at distance ``<= tolerance``, ``False`` for ``<``.
            exclude_self: ``True`` to never count a template as matching itself.

        Returns:
            Integer match count per template (empty when there are no templates).
        """
        if n_templates <= 0:
            return np.zeros(0, dtype=np.int64)
        windows = sliding_window_view(signal_array, m_val)[:n_templates]
        block_rows = max(1, ChebyshevMatchCount._block_elements // (n_templates * m_val))
        counts = np.zeros(n_templates, dtype=np.int64)
        for start in range(0, n_templates, block_rows):
            block = windows[start : start + block_rows]
            distances = np.abs(block[:, None, :] - windows[None, :, :]).max(axis=2)
            matches = distances <= tolerance if inclusive else distances < tolerance
            if exclude_self:
                rows = np.arange(len(block))
                matches[rows, start + rows] = False
            counts[start : start + len(block)] = matches.sum(axis=1)
        return counts
