"""Pin the vectorised Yule-Walker residual variance against the original per-sample loop."""

from __future__ import annotations

import unittest

import numpy as np

from pirn_signal.statistical.ar_model_estimator import ARModelEstimator


class _Reference:
    @staticmethod
    def yule_walker(signal_array: np.ndarray, order: int) -> tuple[list[float], float]:
        lpc_coeffs = ARModelEstimator._levinson_durbin(signal_array, order)
        ar_coeffs = [-float(c) for c in lpc_coeffs[1:]]
        residual = signal_array.copy()
        for sample_idx in range(order, len(signal_array)):
            pred = sum(
                ar_coeffs[lag_idx] * signal_array[sample_idx - lag_idx - 1]
                for lag_idx in range(order)
            )
            residual[sample_idx] = signal_array[sample_idx] - pred
        return ar_coeffs, float(np.var(residual[order:]))


class TestARYuleWalkerResidualEquivalence(unittest.TestCase):
    def test_matches_reference_for_random_and_ar_signals(self) -> None:
        rng = np.random.default_rng(9)
        noise = rng.standard_normal(300)
        ar2 = np.zeros(300)
        for n in range(2, 300):
            ar2[n] = 0.6 * ar2[n - 1] - 0.3 * ar2[n - 2] + noise[n]
        for signal in (noise, ar2, rng.standard_normal(20)):
            for order in (1, 2, 5, 8):
                coeffs, var = ARModelEstimator._compute_ar(signal, order, "yule_walker")
                ref_coeffs, ref_var = _Reference.yule_walker(signal, order)
                assert coeffs == ref_coeffs
                assert abs(var - ref_var) <= 1e-12 * max(1.0, abs(ref_var))

    def test_signal_equal_to_order_plus_one_samples(self) -> None:
        signal = np.array([1.0, 2.0, 0.5, -1.0])
        coeffs, var = ARModelEstimator._compute_ar(signal, 3, "yule_walker")
        ref_coeffs, ref_var = _Reference.yule_walker(signal, 3)
        assert coeffs == ref_coeffs
        assert abs(var - ref_var) <= 1e-12
