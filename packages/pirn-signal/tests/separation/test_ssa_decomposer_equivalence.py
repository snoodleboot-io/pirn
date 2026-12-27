"""Pin the vectorised SSA reconstruction against the original diagonal-averaging loop."""

from __future__ import annotations

import unittest

import numpy as np

from pirn_signal.separation.ssa_decomposer import SSADecomposer


class _Reference:
    @staticmethod
    def ssa(signal_array: np.ndarray, window_length: int, source_count: int) -> np.ndarray:
        signal_length = len(signal_array)
        column_count = signal_length - window_length + 1
        trajectory = np.array([signal_array[c : c + window_length] for c in range(column_count)]).T
        sv_u, sv_s, sv_vt = np.linalg.svd(trajectory, full_matrices=False)
        count = min(source_count, len(sv_s))
        components = np.zeros((count, signal_length))
        for component_idx in range(count):
            rank1 = sv_s[component_idx] * np.outer(sv_u[:, component_idx], sv_vt[component_idx])
            reconstructed = np.zeros(signal_length)
            antidiag_counts = np.zeros(signal_length)
            for col in range(column_count):
                for row in range(window_length):
                    reconstructed[row + col] += rank1[row, col]
                    antidiag_counts[row + col] += 1
            components[component_idx] = reconstructed / antidiag_counts
        return components


class TestSSADecomposerEquivalence(unittest.TestCase):
    def test_components_match_reference(self) -> None:
        rng = np.random.default_rng(1)
        for n, window, k in ((40, 8, 3), (64, 20, 5), (50, 25, 2), (30, 29, 4), (12, 2, 5)):
            x = np.sin(np.linspace(0, 12, n)) + 0.2 * rng.standard_normal(n)
            actual = SSADecomposer._ssa(x, window, k)
            expected = _Reference.ssa(x, window, k)
            assert actual.shape == expected.shape
            np.testing.assert_allclose(actual, expected, rtol=1e-9, atol=1e-10)

    def test_components_sum_to_signal_when_full_rank(self) -> None:
        x = np.random.default_rng(4).standard_normal(33)
        components = SSADecomposer._ssa(x, 6, 6)
        np.testing.assert_allclose(components.sum(axis=0), x, atol=1e-10)

    def test_multichannel_run_matches_reference(self) -> None:
        data = np.random.default_rng(6).standard_normal((2, 40))
        actual = SSADecomposer._run_ssa(data, 10, 3)
        expected = np.concatenate([_Reference.ssa(row, 10, 3) for row in data], axis=0)
        np.testing.assert_allclose(actual, expected, rtol=1e-9, atol=1e-10)
