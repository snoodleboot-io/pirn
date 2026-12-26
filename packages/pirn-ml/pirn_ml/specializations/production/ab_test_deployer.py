"""``ABTestDeployer`` — SubTapestry that compares two model versions on the same
test split and tests the difference for statistical significance.

The two models are evaluated independently by :class:`Evaluator` knots. The
significance test is not implemented: it needs per-sample metric values for
each model (a scalar metric per model carries no variance), which the
evaluators do not yet produce. The combine step raises
``NotImplementedError`` rather than inventing a variance. No traffic is split
or routed by this knot.

Algorithm:
    1. Receive ``model_a``, ``model_b``, ``split``, ``primary_metric``,
       and ``alpha`` via process().
    2. Validate all inputs.
    3. Wire two Evaluator knots (one per model) in an inner Tapestry.
    4. The combine step raises ``NotImplementedError``.

References:
    - Welch (1947) The generalization of "Student's" problem when several
      different population variances are involved.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.parameter import Parameter
from pirn.nodes.sub_tapestry import SubTapestry

from pirn_ml.evaluation.evaluator import Evaluator
from pirn_ml.types.eval_report_payload import EvalReportPayload
from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


@KnotFactory.knot
async def _build_ab_test_result(
    report_a: EvalReportPayload,
    report_b: EvalReportPayload,
    split: SplitManifest,
    primary_metric: str,
    alpha: float,
) -> Mapping[str, Any]:
    raise NotImplementedError(
        "ABTestDeployer: a significance test needs per-sample metric values for each model "
        "(e.g. scipy.stats.ttest_ind over per-row scores); a scalar metric has no variance, "
        "so no synthetic result is produced"
    )


class ABTestDeployer(SubTapestry):
    """A/B comparison of two models with a significance test (not implemented; raises)."""

    def __init__(
        self,
        *,
        model_a: Knot,
        model_b: Knot,
        split: Knot,
        primary_metric: Knot | str,
        alpha: Knot | float = 0.05,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model_a=model_a,
            model_b=model_b,
            split=split,
            primary_metric=primary_metric,
            alpha=alpha,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model_a: ModelManifest,
        model_b: ModelManifest,
        split: SplitManifest,
        primary_metric: str = "",
        alpha: float = 0.05,
        **_: Any,
    ) -> Any:
        """Wire the two evaluations and the (unimplemented) significance test.

        Args:
            model_a: First ModelManifest in the A/B comparison.
            model_b: Second ModelManifest in the A/B comparison.
            split: SplitManifest whose test partition both models are evaluated on.
            primary_metric: Non-empty metric name to compare.
            alpha: Significance level; must be in (0, 1).

        Returns:
            A wired graph whose combine step raises ``NotImplementedError`` when run.

        Raises:
            ValueError: If primary_metric is empty or alpha is out of range.
        """
        if not isinstance(primary_metric, str) or not primary_metric:
            raise ValueError("ABTestDeployer: primary_metric must be a non-empty string")
        if not isinstance(alpha, (int, float)) or alpha <= 0.0 or alpha >= 1.0:
            raise ValueError("ABTestDeployer: alpha must be in (0, 1)")
        alpha_f = float(alpha)
        split_node = Parameter(
            "split", SplitManifest, default=split, _config=KnotConfig(id="split")
        )
        model_a_node = Parameter(
            "model-a", ModelManifest, default=model_a, _config=KnotConfig(id="model-a")
        )
        model_b_node = Parameter(
            "model-b", ModelManifest, default=model_b, _config=KnotConfig(id="model-b")
        )
        eval_a = Evaluator(
            model=model_a_node,
            split=split_node,
            metrics=(primary_metric,),
            _config=KnotConfig(id="eval-a"),
        )
        eval_b = Evaluator(
            model=model_b_node,
            split=split_node,
            metrics=(primary_metric,),
            _config=KnotConfig(id="eval-b"),
        )
        primary_metric_node = Parameter(
            "primary_metric", str, default=primary_metric, _config=KnotConfig(id="primary_metric")
        )
        alpha_node = Parameter("alpha", float, default=alpha_f, _config=KnotConfig(id="alpha"))
        return _build_ab_test_result(
            report_a=eval_a,
            report_b=eval_b,
            split=split_node,
            primary_metric=primary_metric_node,
            alpha=alpha_node,
            _config=KnotConfig(id="combine"),
        )
