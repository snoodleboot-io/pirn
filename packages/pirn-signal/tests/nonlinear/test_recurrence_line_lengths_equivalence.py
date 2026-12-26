"""Pin the run-length-encoded RQA line extraction against the original double loops."""

from __future__ import annotations

import unittest

import numpy as np

from pirn_signal.nonlinear.recurrence_analyzer import RecurrenceAnalyzer


class _Reference:
    @staticmethod
    def diagonal(recurrence_mat: np.ndarray) -> list[int]:
        matrix_size = len(recurrence_mat)
        lengths: list[int] = []
        for offset in range(-(matrix_size - 1), matrix_size):
            if offset == 0:
                continue
            count = 0
            for val in np.diag(recurrence_mat, offset):
                if val:
                    count += 1
                elif count >= 2:
                    lengths.append(count)
                    count = 0
                else:
                    count = 0
            if count >= 2:
                lengths.append(count)
        return lengths

    @staticmethod
    def vertical(recurrence_mat: np.ndarray) -> list[int]:
        matrix_size = len(recurrence_mat)
        lengths: list[int] = []
        for col in range(matrix_size):
            count = 0
            for row in range(matrix_size):
                if recurrence_mat[row, col]:
                    count += 1
                elif count >= 2:
                    lengths.append(count)
                    count = 0
                else:
                    count = 0
            if count >= 2:
                lengths.append(count)
        return lengths


class TestRecurrenceLineLengthsEquivalence(unittest.TestCase):
    def _matrices(self) -> list[np.ndarray]:
        rng = np.random.default_rng(11)
        out: list[np.ndarray] = [
            rng.random((n, n)) < p for n in (1, 2, 3, 8, 25, 40) for p in (0.1, 0.5, 0.9)
        ]
        out.append(np.ones((12, 12), dtype=bool))
        out.append(np.zeros((12, 12), dtype=bool))
        out.append(np.eye(9, dtype=bool))
        out.append(np.triu(np.ones((10, 10), dtype=bool)))  # non-symmetric
        return out

    def test_diagonal_line_length_histogram_matches_reference(self) -> None:
        for mat in self._matrices():
            actual = sorted(RecurrenceAnalyzer._diagonal_line_lengths(mat).tolist())
            assert actual == sorted(_Reference.diagonal(mat)), mat.shape

    def test_vertical_line_length_histogram_matches_reference(self) -> None:
        for mat in self._matrices():
            actual = sorted(RecurrenceAnalyzer._vertical_line_lengths(mat).tolist())
            assert actual == sorted(_Reference.vertical(mat)), mat.shape

    def test_rqa_measures_on_signal_match_reference_formulas(self) -> None:
        signal = np.sin(np.linspace(0, 30, 200)) + 0.1 * np.random.default_rng(2).standard_normal(
            200
        )
        mat = RecurrenceAnalyzer._recurrence_matrix(signal, 2, 1, 0.3)
        rr, det, lam = RecurrenceAnalyzer._compute_rqa(signal, 2, 1, 0.3)
        recurrent = float(mat.sum())
        assert rr == recurrent / mat.size
        assert det == float(sum(_Reference.diagonal(mat))) / recurrent
        assert lam == float(sum(_Reference.vertical(mat))) / recurrent

    def test_empty_matrix_has_no_lines(self) -> None:
        empty = np.zeros((0, 0), dtype=bool)
        assert len(RecurrenceAnalyzer._diagonal_line_lengths(empty)) == 0
        assert len(RecurrenceAnalyzer._vertical_line_lengths(empty)) == 0
