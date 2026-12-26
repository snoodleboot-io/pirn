"""``PropensityScoreMatcherPipeline`` — match treated and control cohorts using propensity score matching.

Algorithm:
    1. Validate treatment_col, covariates, matching_ratio, and caliper.
    2. Estimate propensity scores via logistic regression on covariates. If the
       logistic regression fails to fit (e.g. singular covariate matrix), raise
       ``ValueError`` rather than silently matching on a stale/default score.
    3. Greedily match each treated patient to up to matching_ratio controls within caliper.
    4. Compute standardized mean differences (SMD) per covariate.
    5. Return matched pairs and SMD statistics.

Math:
    Propensity score estimated via logistic regression:

    $$e(X) = P(T=1 \\mid X) = \\frac{1}{1 + e^{-X\\beta}}$$

    Caliper constraint on matched pairs:

    $$|e_i - e_j| \\leq \\delta$$

    where $\\delta$ is the caliper width.

    Standardized mean difference:

    $$\\text{SMD} = \\frac{\\bar{X}_T - \\bar{X}_C}{\\sqrt{(s_T^2 + s_C^2)/2}}$$

References:
    - Rosenbaum, P.R., & Rubin, D.B. (1983). The central role of the propensity score. Biometrika.
"""

from __future__ import annotations

import asyncio
from bisect import bisect_left
from collections.abc import Sequence
from typing import Any, SupportsFloat, SupportsIndex

import numpy as np
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.optional_dependency import OptionalDependency


class PropensityScoreMatcherPipeline(Knot):
    """Match treated and control cohorts using propensity score matching."""

    def __init__(
        self,
        *,
        cohort: Knot | list[dict[str, Any]],
        treatment_col: Knot | str,
        covariates: Knot | tuple[str, ...],
        matching_ratio: Knot | int,
        caliper: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            cohort=cohort,
            treatment_col=treatment_col,
            covariates=covariates,
            matching_ratio=matching_ratio,
            caliper=caliper,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        cohort: list[dict[str, Any]],
        treatment_col: str,
        covariates: Sequence[str],
        matching_ratio: int,
        caliper: float,
        **_: Any,
    ) -> dict[str, Any]:
        """Match treated patients to controls using propensity score matching.

        Args:
            cohort: List of patient records, each containing patient_id,
                covariate columns, and the treatment column.
            treatment_col: Non-empty column name indicating treatment assignment.
            covariates: Non-empty sequence of covariate column names.
            matching_ratio: Minimum 1 controls per treated patient.
            caliper: Positive caliper width for propensity score matching.

        Returns:
            Dict with matched_pairs (list of dicts with treated_id and
            control_ids), n_treated (int), n_matched (int), and
            smd_stats (dict of standardized mean differences per covariate).

        Raises:
            ValueError: If treatment_col is empty, covariates is empty,
                matching_ratio < 1, or caliper <= 0; or if the underlying
                logistic regression fails to fit.
            TypeError: If matching_ratio is not int or caliper is not numeric.
        """
        if not isinstance(treatment_col, str) or not treatment_col:
            raise ValueError(
                "PropensityScoreMatcherPipeline: treatment_col must be a non-empty string"
            )
        if not isinstance(covariates, (list, tuple)) or len(covariates) == 0:
            raise ValueError(
                "PropensityScoreMatcherPipeline: covariates must be a non-empty sequence"
            )
        if not isinstance(matching_ratio, int) or matching_ratio < 1:
            raise ValueError("PropensityScoreMatcherPipeline: matching_ratio must be >= 1")
        if not isinstance(caliper, (int, float)) or float(caliper) <= 0.0:
            raise ValueError("PropensityScoreMatcherPipeline: caliper must be > 0.0")
        return await asyncio.to_thread(
            self._run_psm, cohort, treatment_col, covariates, matching_ratio, float(caliper)
        )

    @staticmethod
    def _safe_float(raw_value: object) -> float:
        if isinstance(raw_value, memoryview):
            raw_value = raw_value.tobytes()
        if not isinstance(raw_value, (str, bytes, bytearray, SupportsFloat, SupportsIndex)):
            return 0.0
        try:
            return float(raw_value)
        except (ValueError, TypeError):
            return 0.0

    @staticmethod
    def _smd(treated_vals: np.ndarray, control_vals: np.ndarray) -> float:
        """Standardized mean difference between two groups.

        The pooled denominator uses sample variances (``ddof=1``), which are
        undefined for a group of fewer than two values; the SMD is then
        undefined too and ``nan`` is returned explicitly rather than letting
        numpy emit ``Degrees of freedom <= 0`` and propagate a ``nan``.
        """
        if treated_vals.size < 2 or control_vals.size < 2:
            return float("nan")
        mean_diff = treated_vals.mean() - control_vals.mean()
        pooled_var = (np.var(treated_vals, ddof=1) + np.var(control_vals, ddof=1)) / 2.0
        if pooled_var == 0.0:
            return 0.0
        return float(mean_diff / np.sqrt(pooled_var))

    @staticmethod
    def _take_nearest(
        sorted_ps: list[float],
        sorted_idx: list[int],
        ps_treated: float,
        caliper: float,
        matching_ratio: int,
    ) -> list[int]:
        """Remove and return the ``matching_ratio`` unused controls nearest ``ps_treated``.

        ``sorted_ps`` / ``sorted_idx`` hold the unused controls ordered by
        ``(propensity, cohort index)``. Candidates are those within ``caliper``; they are
        returned ordered by ``(distance, cohort index)``, the order a stable sort of the
        controls in cohort order by distance gives. The search walks outward from the
        treated record's insertion point, so it touches only the chosen controls and the
        first out-of-caliper neighbour on each side.
        """
        control_count = len(sorted_ps)
        right = bisect_left(sorted_ps, ps_treated)
        # The left side holds propensities below ps_treated, walked nearest-first one run of
        # equal propensities at a time; each run is taken in ascending cohort index.
        left_boundary = right
        left_pos = 0
        left_end = -1
        left_open = True
        right_open = True
        chosen_positions: list[int] = []
        while len(chosen_positions) < matching_ratio:
            if left_open and left_pos > left_end:
                if left_boundary == 0:
                    left_open = False
                else:
                    left_end = left_boundary - 1
                    left_pos = bisect_left(sorted_ps, sorted_ps[left_end], 0, left_end + 1)
                    left_boundary = left_pos
            left_key: tuple[float, int] | None = None
            if left_open:
                left_dist = abs(sorted_ps[left_pos] - ps_treated)
                if left_dist <= caliper:
                    left_key = (left_dist, sorted_idx[left_pos])
                else:
                    left_open = False
            right_key: tuple[float, int] | None = None
            if right_open and right < control_count:
                right_dist = abs(sorted_ps[right] - ps_treated)
                if right_dist <= caliper:
                    right_key = (right_dist, sorted_idx[right])
                else:
                    right_open = False
            if left_key is None and right_key is None:
                break
            if right_key is None or (left_key is not None and left_key < right_key):
                chosen_positions.append(left_pos)
                left_pos += 1
            else:
                chosen_positions.append(right)
                right += 1
        chosen = [sorted_idx[position] for position in chosen_positions]
        for position in sorted(chosen_positions, reverse=True):
            del sorted_ps[position]
            del sorted_idx[position]
        return chosen

    @staticmethod
    def _run_psm(
        cohort: list[dict[str, Any]],
        treatment_col: str,
        covariates: Sequence[str],
        matching_ratio: int,
        caliper: float,
    ) -> dict[str, Any]:
        for record_index, record in enumerate(cohort):
            if "patient_id" not in record:
                raise ValueError(
                    f"PropensityScoreMatcherPipeline: cohort[{record_index}] missing required "
                    f"field 'patient_id'; got: {list(record)}"
                )
            if treatment_col not in record:
                raise ValueError(
                    f"PropensityScoreMatcherPipeline: cohort[{record_index}] missing required "
                    f"field '{treatment_col}'; got: {list(record)}"
                )
        treated_idx = [
            cohort_index for cohort_index, record in enumerate(cohort) if record[treatment_col]
        ]
        control_idx = [
            cohort_index for cohort_index, record in enumerate(cohort) if not record[treatment_col]
        ]

        covariate_matrix = np.array(
            [
                [
                    PropensityScoreMatcherPipeline._safe_float(record.get(col, 0))
                    for col in covariates
                ]
                for record in cohort
            ]
        )
        treatment_labels = np.array([1 if record[treatment_col] else 0 for record in cohort])

        ps = np.full(len(cohort), 0.5)
        if len(np.unique(treatment_labels)) > 1:
            linear_model = OptionalDependency.require(
                "sklearn.linear_model", extra="health", package="pirn-health"
            )
            try:
                lr = linear_model.LogisticRegression(max_iter=500, random_state=0)
                lr.fit(covariate_matrix, treatment_labels)
                probabilities: np.ndarray = lr.predict_proba(covariate_matrix)
                ps = probabilities[:, 1]
            except Exception as exc:
                raise ValueError(
                    f"PropensityScoreMatcherPipeline: propensity model failed to fit: {exc}"
                ) from exc

        used_controls: set[int] = set()
        matched_treated_idx: list[int] = []
        matched_pairs: list[dict[str, Any]] = []
        n_matched = 0

        # Controls sorted once by (propensity, cohort index); matched controls are deleted from
        # these parallel lists, so each treated record only searches its caliper window.
        ordered_controls = sorted(control_idx, key=lambda ctrl: (ps[ctrl], ctrl))
        sorted_ps: list[float] = [float(ps[ctrl]) for ctrl in ordered_controls]
        sorted_idx: list[int] = ordered_controls

        for treated_cohort_index in treated_idx:
            ps_treated = float(ps[treated_cohort_index])
            chosen = PropensityScoreMatcherPipeline._take_nearest(
                sorted_ps, sorted_idx, ps_treated, caliper, matching_ratio
            )
            if not chosen:
                continue
            matched_pairs.append(
                {
                    "treated_id": cohort[treated_cohort_index]["patient_id"],
                    "control_ids": [
                        cohort[ctrl_cohort_index]["patient_id"] for ctrl_cohort_index in chosen
                    ],
                }
            )
            used_controls.update(chosen)
            matched_treated_idx.append(treated_cohort_index)
            n_matched += 1

        matched_control_idx = list(used_controls)

        smd_stats: dict[str, float] = {}
        for covariate_index, col in enumerate(covariates):
            if matched_treated_idx and matched_control_idx:
                treated_vals = covariate_matrix[matched_treated_idx, covariate_index]
                ctrl_vals = covariate_matrix[matched_control_idx, covariate_index]
                smd_stats[col] = PropensityScoreMatcherPipeline._smd(treated_vals, ctrl_vals)
            else:
                smd_stats[col] = 0.0

        return {
            "matched_pairs": matched_pairs,
            "n_treated": len(treated_idx),
            "n_matched": n_matched,
            "smd_stats": smd_stats,
        }
