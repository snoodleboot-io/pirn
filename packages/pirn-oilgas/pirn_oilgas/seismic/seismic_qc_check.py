"""``SeismicQCCheck`` — quality-check seismic data and raise ValueError on failing datasets.

Algorithm:
    1. Receive a seismic data dict, a ``max_null_pct`` threshold, a positive
       ``min_fold``, and a positive ``max_amplitude``.
    2. Validate all numeric inputs.
    3. Check the actual fold against ``min_fold``, the null-trace percentage
       against ``max_null_pct``, and the largest absolute sample amplitude of the
       non-null traces against ``max_amplitude``; raise ``ValueError`` on failure.
    4. Return a QC result dict with trace count. A failing dataset never
       reaches this point, so ``passed`` is always ``True`` and ``issues`` is
       always empty in a returned result.

Math:
    Null trace percentage:

    $$p_{null} = \\frac{N_{null}}{N_{total}} \\times 100 \\quad [\\%]$$

    Peak amplitude over the non-null traces:

    $$A_{max} = \\max_{t,\\, i} |x_{t,i}|$$

References:
    - Brown, A.R. (2011). *Interpretation of Three-Dimensional Seismic Data*,
      7th ed. SEG/AAPG Memoir 42, Appendix A (seismic data quality criteria).
    - Liner, C.L. (2004). *Elements of 3D Seismology*, 2nd ed. PennWell,
      Chapter 3 (acquisition quality control).
"""

from __future__ import annotations

from typing import Any, cast

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class SeismicQCCheck(Knot):
    """Check seismic data quality; raise on fold or null-percentage violations."""

    def __init__(
        self,
        *,
        data: Knot,
        max_null_pct: Knot | float,
        min_fold: Knot | int,
        max_amplitude: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            data=data,
            max_null_pct=max_null_pct,
            min_fold=min_fold,
            max_amplitude=max_amplitude,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        data: dict[str, Any],
        max_null_pct: float,
        min_fold: int,
        max_amplitude: float,
        **_: Any,
    ) -> dict[str, Any]:
        """Run QC checks and return pass/fail status with trace count and issues.

        Args:
            data: Dict with ``traces`` (list whose items are ``None`` for a null
                trace, a dict with a ``samples`` sequence, or a numeric sequence) and
                ``fold`` (int).
            max_null_pct: Maximum allowed null trace percentage in [0, 100].
            min_fold: Minimum required CMP fold (positive integer).
            max_amplitude: Maximum allowed absolute amplitude (positive float).

        Returns:
            Dict with ``passed`` (bool), ``trace_count`` (int), and
            ``issues`` (list[str], always empty: failures raise).

        Raises:
            TypeError: If an input has the wrong type or a trace is malformed.
            ValueError: If an input is out of range, or the fold is below ``min_fold``,
                the null percentage exceeds ``max_null_pct``, or a sample amplitude
                exceeds ``max_amplitude``.
        """
        if not isinstance(max_null_pct, (int, float)):
            raise TypeError("SeismicQCCheck: max_null_pct must be numeric")
        if not (0 <= max_null_pct <= 100):
            raise ValueError("SeismicQCCheck: max_null_pct must be in [0, 100]")
        if not isinstance(min_fold, int):
            raise TypeError("SeismicQCCheck: min_fold must be an int")
        if min_fold <= 0:
            raise ValueError("SeismicQCCheck: min_fold must be positive")
        if not isinstance(max_amplitude, (int, float)):
            raise TypeError("SeismicQCCheck: max_amplitude must be numeric")
        if max_amplitude <= 0:
            raise ValueError("SeismicQCCheck: max_amplitude must be positive")
        if not isinstance(data, dict):
            raise TypeError("SeismicQCCheck: data must be a dict")
        fold: int = int(data.get("fold", 0))
        traces: list[Any] = data.get("traces", [])
        if fold < min_fold:
            raise ValueError(f"SeismicQCCheck: fold {fold} is below minimum {min_fold}")
        null_count = sum(1 for t in traces if t is None)
        null_pct = (null_count / len(traces) * 100.0) if traces else 0.0
        if null_pct > max_null_pct:
            raise ValueError(f"SeismicQCCheck: null_pct {null_pct:.1f} exceeds max {max_null_pct}")
        for index, trace in enumerate(traces):
            if trace is None:
                continue
            samples = cast("Any", trace["samples"] if isinstance(trace, dict) else trace)
            if not isinstance(samples, (list, tuple)):
                raise TypeError(
                    f"SeismicQCCheck: trace {index} must be None, a dict with 'samples', "
                    "or a sequence of numbers"
                )
            peak = max((abs(float(s)) for s in cast("list[float]", samples)), default=0.0)
            if peak > max_amplitude:
                raise ValueError(
                    f"SeismicQCCheck: trace {index} amplitude {peak} exceeds max {max_amplitude}"
                )
        return {
            "passed": True,
            "trace_count": len(traces),
            "issues": [],
        }
