"""Pin the sorted/bisect greedy matching against the original per-treated candidate scan."""

from __future__ import annotations

import importlib.util
import unittest
from typing import Any

import numpy as np

from pirn_health.trials.propensity_score_matcher_pipeline import (
    PropensityScoreMatcherPipeline,
)


class _Reference:
    @staticmethod
    def greedy(
        ps: np.ndarray,
        treated_idx: list[int],
        control_idx: list[int],
        matching_ratio: int,
        caliper: float,
    ) -> list[tuple[int, list[int]]]:
        used: set[int] = set()
        pairs: list[tuple[int, list[int]]] = []
        for treated in treated_idx:
            ps_treated = ps[treated]
            candidates = [
                c for c in control_idx if c not in used and abs(ps[c] - ps_treated) <= caliper
            ]
            candidates.sort(key=lambda c: abs(ps[c] - ps_treated))
            chosen = candidates[:matching_ratio]
            if not chosen:
                continue
            pairs.append((treated, chosen))
            used.update(chosen)
        return pairs

    @staticmethod
    def fast(
        ps: np.ndarray,
        treated_idx: list[int],
        control_idx: list[int],
        matching_ratio: int,
        caliper: float,
    ) -> list[tuple[int, list[int]]]:
        ordered = sorted(control_idx, key=lambda c: (ps[c], c))
        sorted_ps = [float(ps[c]) for c in ordered]
        sorted_idx = list(ordered)
        pairs: list[tuple[int, list[int]]] = []
        for treated in treated_idx:
            chosen = PropensityScoreMatcherPipeline._take_nearest(
                sorted_ps, sorted_idx, float(ps[treated]), caliper, matching_ratio
            )
            if chosen:
                pairs.append((treated, chosen))
        return pairs


class TestGreedyMatchingOrder(unittest.TestCase):
    def _split(self, labels: np.ndarray) -> tuple[list[int], list[int]]:
        treated = [i for i, v in enumerate(labels) if v]
        control = [i for i, v in enumerate(labels) if not v]
        return treated, control

    def test_matches_reference_on_random_scores(self) -> None:
        rng = np.random.default_rng(42)
        for trial in range(60):
            n = int(rng.integers(5, 80))
            ps = rng.random(n)
            labels = rng.random(n) < rng.uniform(0.1, 0.6)
            treated, control = self._split(labels)
            for ratio in (1, 2, 3):
                for caliper in (0.0, 0.01, 0.1, 0.5, 2.0):
                    assert _Reference.fast(ps, treated, control, ratio, caliper) == (
                        _Reference.greedy(ps, treated, control, ratio, caliper)
                    ), (trial, ratio, caliper)

    def test_matches_reference_with_heavy_ties(self) -> None:
        rng = np.random.default_rng(5)
        for trial in range(60):
            n = int(rng.integers(5, 60))
            ps = rng.integers(0, 6, n) / 10.0  # many equal scores, exact caliper edges
            labels = rng.random(n) < 0.4
            treated, control = self._split(labels)
            for ratio in (1, 2, 4):
                for caliper in (0.0, 0.1, 0.2, 0.3, 1.0):
                    assert _Reference.fast(ps, treated, control, ratio, caliper) == (
                        _Reference.greedy(ps, treated, control, ratio, caliper)
                    ), (trial, ratio, caliper)

    def test_equidistant_left_and_right_prefers_lower_cohort_index(self) -> None:
        ps = np.array([0.4, 0.5, 0.6, 0.5])
        assert _Reference.fast(ps, [1], [0, 2, 3], 3, 0.2) == [(1, [3, 0, 2])]
        ps = np.array([0.6, 0.5, 0.4])
        assert _Reference.fast(ps, [1], [0, 2], 2, 0.2) == [(1, [0, 2])]

    def test_no_candidate_outside_caliper_and_none_left(self) -> None:
        ps = np.array([0.1, 0.9])
        assert _Reference.fast(ps, [0], [1], 1, 0.5) == []
        assert _Reference.fast(ps, [0], [], 1, 0.5) == []

    def test_take_nearest_removes_only_chosen_controls(self) -> None:
        sorted_ps = [0.1, 0.2, 0.3, 0.9]
        sorted_idx = [10, 11, 12, 13]
        chosen = PropensityScoreMatcherPipeline._take_nearest(sorted_ps, sorted_idx, 0.25, 0.2, 2)
        assert chosen == [11, 12]
        assert sorted_idx == [10, 13]
        assert sorted_ps == [0.1, 0.9]

    def test_take_nearest_does_not_scan_the_whole_pool(self) -> None:
        reads = 0

        class CountingList(list[float]):
            def __getitem__(self, key: Any) -> Any:
                nonlocal reads
                reads += 1
                return super().__getitem__(key)

        pool = CountingList(i / 10000.0 for i in range(10000))
        indices = list(range(10000))
        chosen = PropensityScoreMatcherPipeline._take_nearest(pool, indices, 0.5, 0.4, 1)
        assert len(chosen) == 1
        assert reads < 100  # bisect probes plus a handful of neighbours, not O(pool)


@unittest.skipIf(importlib.util.find_spec("sklearn") is None, "sklearn not installed")
class TestRunPsmEndToEnd(unittest.TestCase):
    def test_run_psm_matches_reference_greedy_on_fitted_scores(self) -> None:
        from sklearn.linear_model import LogisticRegression

        rng = np.random.default_rng(0)
        cohort: list[dict[str, Any]] = [
            {
                "patient_id": i,
                "t": i % 5 == 0,
                "age": float(rng.normal(50 + 6 * (i % 5 == 0), 10)),
                "bmi": float(np.round(rng.normal(27, 4))),
            }
            for i in range(300)
        ]
        for ratio, caliper in ((1, 0.05), (2, 0.2), (3, 1.0)):
            result = PropensityScoreMatcherPipeline._run_psm(
                cohort, "t", ["age", "bmi"], ratio, caliper
            )
            x = np.array([[r["age"], r["bmi"]] for r in cohort])
            y = np.array([1 if r["t"] else 0 for r in cohort])
            ps = LogisticRegression(max_iter=500, random_state=0).fit(x, y).predict_proba(x)[:, 1]
            treated = [i for i, r in enumerate(cohort) if r["t"]]
            control = [i for i, r in enumerate(cohort) if not r["t"]]
            expected = _Reference.greedy(ps, treated, control, ratio, caliper)
            assert result["matched_pairs"] == [
                {"treated_id": t, "control_ids": c} for t, c in expected
            ]
            assert result["n_matched"] == len(expected)
