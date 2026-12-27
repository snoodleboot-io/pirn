"""Pin the vectorised template/pair counting against the original Python pair loops."""

from __future__ import annotations

import unittest
import warnings

import numpy as np
from numpy.typing import NDArray

from pirn_signal.nonlinear._chebyshev_match_count import ChebyshevMatchCount
from pirn_signal.nonlinear._delay_embedding import DelayEmbedding
from pirn_signal.nonlinear._sample_entropy import SampleEntropy
from pirn_signal.nonlinear.correlation_dimension_estimator import CorrelationDimensionEstimator
from pirn_signal.nonlinear.entropy_estimator import EntropyEstimator


class _Reference:
    """The pre-vectorisation implementations, kept verbatim as an oracle."""

    @staticmethod
    def match_count(signal_array: np.ndarray, m_val: int, tolerance: float) -> int:
        signal_length = len(signal_array)
        count = 0
        for template_idx in range(signal_length - m_val):
            template = signal_array[template_idx : template_idx + m_val]
            for compare_idx in range(signal_length - m_val):
                if (
                    template_idx != compare_idx
                    and np.max(np.abs(signal_array[compare_idx : compare_idx + m_val] - template))
                    < tolerance
                ):
                    count += 1
        return count

    @staticmethod
    def sample_entropy(signal_array: np.ndarray, m_val: int, tolerance: float) -> float:
        longer = _Reference.match_count(signal_array, m_val + 1, tolerance)
        base = _Reference.match_count(signal_array, m_val, tolerance)
        if base == 0:
            return 0.0
        return float(-np.log(longer / base))

    @staticmethod
    def approx_phi(signal_array: np.ndarray, m_val: int, tolerance: float) -> float:
        signal_length = len(signal_array)
        counts: list[float] = []
        for template_idx in range(signal_length - m_val + 1):
            template = signal_array[template_idx : template_idx + m_val]
            match_count = sum(
                1
                for compare_idx in range(signal_length - m_val + 1)
                if np.max(np.abs(signal_array[compare_idx : compare_idx + m_val] - template))
                <= tolerance
            )
            counts.append(float(match_count) / (signal_length - m_val + 1))
        return float(np.mean(np.log(counts)))

    @staticmethod
    def corr_dim(signal_array: np.ndarray, embedding_dim: int, r_min: float, r_max: float) -> float:
        embedded = DelayEmbedding.embed(signal_array, embedding_dim)
        n_pts = len(embedded)
        if n_pts < 4:
            return 0.0
        dists: list[float] = []
        for i in range(n_pts):
            for j in range(i + 1, n_pts):
                dists.append(float(np.linalg.norm(embedded[i] - embedded[j])))
        dists_arr = np.array(dists)
        n_pairs = len(dists_arr)
        radii = np.logspace(float(np.log10(r_min)), float(np.log10(r_max)), 20)
        log_r: list[float] = []
        log_c: list[float] = []
        for radius in radii.tolist():
            correlation_integral = float(np.sum(dists_arr < radius)) / n_pairs
            if correlation_integral > 0:
                log_r.append(float(np.log(radius)))
                log_c.append(float(np.log(correlation_integral)))
        if len(log_r) < 2:
            return 0.0
        coeffs = np.polyfit(log_r, log_c, 1)
        return float(max(0.0, coeffs[0]))


class TestNonlinearPairLoopsEquivalence(unittest.TestCase):
    def _signals(self) -> list[NDArray[np.float64]]:
        rng = np.random.default_rng(7)
        return [
            rng.standard_normal(60),
            rng.standard_normal(130),
            np.sin(np.linspace(0, 20, 90)),
            np.round(rng.standard_normal(80), 1),  # many exact ties
            np.zeros(40),  # constant
            np.ones(25) * 3.0,
            rng.standard_normal(7),  # short
        ]

    def test_sample_entropy_matches_reference(self) -> None:
        for signal in self._signals():
            for m_val in (1, 2, 3):
                for tol in (0.0, 0.1, 0.2 * float(np.std(signal)), 0.5, 5.0):
                    expected = _Reference.sample_entropy(signal, m_val, tol)
                    actual = SampleEntropy.compute(signal, m_val, tol)
                    assert actual == expected, (len(signal), m_val, tol)

    def test_sample_entropy_ties_at_exactly_r_are_excluded(self) -> None:
        signal = np.array([0.0, 0.5, 0.0, 0.5, 0.0, 0.5, 0.0, 1.0, 0.0, 0.5])
        for tol in (0.5, 0.5000001, 0.4999999):
            assert SampleEntropy.compute(signal, 1, tol) == _Reference.sample_entropy(
                signal, 1, tol
            )
        assert SampleEntropy._match_count(signal, 1, 0.5) == _Reference.match_count(signal, 1, 0.5)

    def test_sample_entropy_short_signal_has_no_templates(self) -> None:
        assert SampleEntropy._match_count(np.array([1.0, 2.0]), 2, 0.5) == 0
        assert SampleEntropy.compute(np.array([1.0, 2.0]), 2, 0.5) == 0.0

    def test_approx_entropy_matches_reference(self) -> None:
        for signal in self._signals():
            for m_val in (1, 2, 3):
                for tol in (0.0, 0.1, 0.2 * float(np.std(signal)), 0.5, 5.0):
                    expected = _Reference.approx_phi(signal, m_val, tol) - _Reference.approx_phi(
                        signal, m_val + 1, tol
                    )
                    actual = EntropyEstimator._approx_entropy(signal, m_val, tol)
                    assert abs(actual - expected) <= 1e-12, (len(signal), m_val, tol)

    def test_approx_entropy_ties_at_exactly_r_are_included(self) -> None:
        signal = np.array([0.0, 0.5, 0.0, 0.5, 1.0, 0.5, 0.0, 0.5])
        for tol in (0.5, 0.5000001, 0.4999999):
            assert EntropyEstimator._approx_entropy_phi(signal, 2, tol) == (
                _Reference.approx_phi(signal, 2, tol)
            )

    def test_approx_entropy_signal_shorter_than_template_is_nan(self) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            assert np.isnan(EntropyEstimator._approx_entropy_phi(np.array([1.0]), 3, 0.1))

    def test_corr_dim_matches_reference(self) -> None:
        for signal in self._signals():
            for emb in (1, 2, 3):
                expected = _Reference.corr_dim(signal, emb, 0.05, 2.0)
                actual = CorrelationDimensionEstimator._corr_dim(signal, emb, 0.05, 2.0)
                assert abs(actual - expected) <= 1e-9, (len(signal), emb)

    def test_corr_dim_short_embedding_returns_zero(self) -> None:
        assert CorrelationDimensionEstimator._corr_dim(np.arange(4.0), 3, 0.1, 1.0) == 0.0

    def test_blocking_does_not_change_counts(self) -> None:
        rng = np.random.default_rng(3)
        signal = rng.standard_normal(120)
        whole = SampleEntropy._match_count(signal, 2, 0.3)
        original = ChebyshevMatchCount._block_elements
        try:
            ChebyshevMatchCount._block_elements = 1  # one template row per block
            blocked = SampleEntropy._match_count(signal, 2, 0.3)
        finally:
            ChebyshevMatchCount._block_elements = original
        assert blocked == whole == _Reference.match_count(signal, 2, 0.3)

    def test_corr_dim_blocking_does_not_change_result(self) -> None:
        signal = np.random.default_rng(5).standard_normal(70)
        whole = CorrelationDimensionEstimator._corr_dim(signal, 2, 0.1, 2.0)
        original = CorrelationDimensionEstimator._block_elements
        try:
            CorrelationDimensionEstimator._block_elements = 1
            blocked = CorrelationDimensionEstimator._corr_dim(signal, 2, 0.1, 2.0)
        finally:
            CorrelationDimensionEstimator._block_elements = original
        assert blocked == whole
