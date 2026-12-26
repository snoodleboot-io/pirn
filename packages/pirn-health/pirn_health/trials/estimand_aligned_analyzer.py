"""``EstimandAlignedAnalyzer`` — filter records to an estimand strategy.

Filters records to an ICH E9(R1) estimand strategy. ``treatment-policy`` and
``composite-strategy`` keep every record (intercurrent events are part of
the outcome). ``hypothetical``, ``while-on-treatment`` and
``principal-stratum`` need imputation, event-time truncation or stratum
modelling that is not implemented, so they raise ``NotImplementedError``
rather than returning an approximation.

Algorithm:
    1. Validate strategy and intercurrent_event_codes.
    2. Return every record for treatment-policy and composite-strategy.
    3. Raise NotImplementedError for hypothetical, while-on-treatment and principal-stratum.

References:
    - ICH E9(R1). (2019). Addendum on Estimands and Sensitivity Analysis in Clinical Trials.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_health.types.clinical_trial_record import ClinicalTrialRecord


class EstimandAlignedAnalyzer(Knot):
    """Project trial records onto a chosen estimand strategy."""

    _supported_strategies: ClassVar[frozenset[str]] = frozenset(
        {
            "treatment-policy",
            "hypothetical",
            "while-on-treatment",
            "principal-stratum",
            "composite-strategy",
        }
    )

    def __init__(
        self,
        *,
        records: Knot | Sequence[ClinicalTrialRecord],
        strategy: Knot | str,
        intercurrent_event_codes: Knot | Sequence[str] = (),
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            records=records,
            strategy=strategy,
            intercurrent_event_codes=intercurrent_event_codes,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        records: Sequence[ClinicalTrialRecord],
        strategy: str,
        intercurrent_event_codes: Sequence[str] = (),
        **_: Any,
    ) -> tuple[ClinicalTrialRecord, ...]:
        """Filter trial records according to the estimand strategy.

        Args:
            records: Sequence of ClinicalTrialRecord objects to filter.
            strategy: One of 'treatment-policy', 'hypothetical', 'while-on-treatment',
                'principal-stratum', 'composite-strategy'.
            intercurrent_event_codes: Sequence of intercurrent event codes.

        Returns:
            Tuple of every ClinicalTrialRecord (treatment-policy and composite-strategy).

        Raises:
            TypeError: If strategy is not a string or intercurrent_event_codes is not a sequence.
            ValueError: If strategy is not one of the five ICH E9(R1) strategies.
            NotImplementedError: If strategy is ``hypothetical``, ``while-on-treatment`` or
                ``principal-stratum``.
        """
        if not isinstance(strategy, str):
            raise TypeError("EstimandAlignedAnalyzer: strategy must be a string")
        if strategy not in self._supported_strategies:
            raise ValueError(
                f"EstimandAlignedAnalyzer: strategy {strategy!r} not supported; "
                f"choose from {sorted(self._supported_strategies)!r}"
            )
        if not isinstance(intercurrent_event_codes, (list, tuple)):
            raise TypeError(
                "EstimandAlignedAnalyzer: intercurrent_event_codes must be list or tuple"
            )
        for code in intercurrent_event_codes:
            if not isinstance(code, str) or not code:
                raise ValueError(
                    "EstimandAlignedAnalyzer: intercurrent_event_codes must be non-empty strings"
                )
        if strategy in ("treatment-policy", "composite-strategy"):
            return tuple(records)
        raise NotImplementedError(
            f"EstimandAlignedAnalyzer: strategy {strategy!r} is not implemented (real "
            "implementation needs imputation, event-time truncation or principal-stratum "
            "modelling of the intercurrent events); no approximate record filter is substituted"
        )
