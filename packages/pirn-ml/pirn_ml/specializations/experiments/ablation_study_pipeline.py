"""``AblationStudyPipeline`` — train ``len(feature_groups) + 1`` models
(one full + one per leave-one-group-out) and report per-group metric
impact relative to the full-feature model.

The pipeline composes one :class:`Trainer` + :class:`Evaluator` per
ablation arm in a single inner :class:`Tapestry`. The output is a
``Mapping[str, EvalReportPayload]`` keyed by ablation arm name; the ``"full"``
arm is the no-ablation reference. Each leave-out arm receives its own
:class:`SplitManifest` whose partitions have that group's columns removed
from ``feature_names``, so the arm's :class:`Trainer` sees only the remaining
features. Every column named in a group must be a feature of the split's train
partition. Fitting and scoring are done by the :class:`Trainer` and
:class:`Evaluator` knots, which raise ``NotImplementedError`` in their base
classes until concrete subclasses are supplied.

Algorithm:
    1. Receive ``split`` (SplitManifest), ``algorithm`` (str), ``feature_groups``
       (Mapping[str, Sequence[str]]), and ``metrics`` (Sequence[str]) via process().
    2. Validate all inputs.
    3. Wire one Trainer + Evaluator per ablation arm (full + per-group leave-out).
    4. Run the inner Tapestry and collect per-arm EvalReports.


References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.parameter import Parameter
from pirn.nodes.aggregator import Aggregator
from pirn.nodes.sub_tapestry import SubTapestry

from pirn_ml.evaluation.evaluator import Evaluator
from pirn_ml.training.trainer import Trainer
from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.eval_report_payload import EvalReportPayload
from pirn_ml.types.split_manifest import SplitManifest


@KnotFactory.knot
async def _combine_ablation_reports(
    arm_names: list[str],
    arm_reports: list[EvalReportPayload],
) -> Mapping[str, EvalReportPayload]:
    return dict(zip(arm_names, arm_reports, strict=False))


class AblationStudyPipeline(SubTapestry):
    """Train a full + per-feature-group leave-out arm; collect reports."""

    _full_arm_name: ClassVar[str] = "full"

    def __init__(
        self,
        *,
        split: Knot,
        algorithm: Knot | str,
        feature_groups: Knot | Mapping[str, Sequence[str]],
        metrics: Knot | Sequence[str],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            algorithm=algorithm,
            feature_groups=feature_groups,
            metrics=metrics,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        algorithm: str = "",
        feature_groups: Mapping[str, Sequence[str]] | None = None,
        metrics: Sequence[str] = (),
        **_: Any,
    ) -> Any:
        """Train and evaluate the full model plus each leave-one-group-out arm and return a report mapping keyed by arm name.

        Args:
            split: SplitManifest used for all ablation-arm training and evaluation.
            algorithm: Non-empty algorithm name string.
            feature_groups: Non-empty mapping of group name to column list.
            metrics: Non-empty sequence of metric name strings.

        Returns:
            Mapping of arm name (including ``"full"``) to EvalReportPayload for that arm.

        Raises:
            ValueError: If algorithm, feature_groups, or metrics are invalid, or a
                group names a column that is not a feature of the train partition.
            TypeError: If any inner evaluator output is not an EvalReportPayload.
        """
        if not isinstance(algorithm, str) or not algorithm:
            raise ValueError("AblationStudyPipeline: algorithm must be a non-empty string")
        fg = feature_groups or {}
        if not isinstance(fg, Mapping) or not fg:
            raise ValueError(
                "AblationStudyPipeline: feature_groups must be a non-empty "
                "Mapping[str, Sequence[str]]"
            )
        for group_name, columns in fg.items():
            if not isinstance(group_name, str) or not group_name:
                raise ValueError(
                    "AblationStudyPipeline: feature_groups keys must be non-empty strings"
                )
            if group_name == self._full_arm_name:
                raise ValueError(
                    f"AblationStudyPipeline: feature_groups key "
                    f"{self._full_arm_name!r} is reserved for the full arm"
                )
            column_tuple = tuple(columns)
            if not column_tuple:
                raise ValueError(
                    f"AblationStudyPipeline: feature_groups[{group_name!r}] must be non-empty"
                )
            for column in column_tuple:
                if not isinstance(column, str) or not column:
                    raise ValueError(
                        "AblationStudyPipeline: every column name must be a non-empty string"
                    )
        metric_tuple = tuple(metrics)
        if not metric_tuple:
            raise ValueError("AblationStudyPipeline: metrics must be non-empty")
        for metric in metric_tuple:
            if not isinstance(metric, str) or not metric:
                raise ValueError(
                    "AblationStudyPipeline: every metric name must be a non-empty string"
                )
        frozen_groups = {name: tuple(cols) for name, cols in fg.items()}
        known_features = set(split.train.feature_names)
        for group_name, group_columns in frozen_groups.items():
            unknown = [c for c in group_columns if c not in known_features]
            if unknown:
                raise ValueError(
                    f"AblationStudyPipeline: feature_groups[{group_name!r}] names columns "
                    f"{unknown} that are not features of the train partition"
                )
        arm_names = [self._full_arm_name, *sorted(frozen_groups.keys())]
        arm_report_nodes: list[Knot] = []
        for arm in arm_names:
            arm_split = (
                split
                if arm == self._full_arm_name
                else self._without_columns(split, frozen_groups[arm])
            )
            split_node = Parameter(
                f"split_{arm}",
                SplitManifest,
                default=arm_split,
                _config=KnotConfig(id=f"split_{arm}"),
            )
            model = Trainer(
                split=split_node,
                algorithm=algorithm,
                hyperparameters={"ablation_arm": arm},
                _config=KnotConfig(id=f"train_{arm}"),
            )
            arm_report_nodes.append(
                Evaluator(
                    model=model,
                    split=split_node,
                    metrics=metric_tuple,
                    _config=KnotConfig(id=f"evaluate_{arm}"),
                )
            )
        arm_names_node = Parameter(
            "arm_names", list, default=arm_names, _config=KnotConfig(id="arm_names")
        )
        collected_reports = Aggregator(
            combine=self._reports_in_order,
            _config=KnotConfig(id="collect-reports"),
            **{f"r{i}": arm_report_nodes[i] for i in range(len(arm_report_nodes))},
        )
        return _combine_ablation_reports(
            arm_names=arm_names_node,
            arm_reports=collected_reports,
            _config=KnotConfig(id="combine"),
        )

    @staticmethod
    def _without_columns(split: SplitManifest, columns: tuple[str, ...]) -> SplitManifest:
        """Return ``split`` with ``columns`` removed from every partition's feature names."""
        dropped = frozenset(columns)
        return SplitManifest(
            train=AblationStudyPipeline._strip(split.train, dropped),
            test=AblationStudyPipeline._strip(split.test, dropped),
            validation=(
                AblationStudyPipeline._strip(split.validation, dropped)
                if split.validation is not None
                else None
            ),
        )

    @staticmethod
    def _strip(dataset: DatasetManifest, dropped: frozenset[str]) -> DatasetManifest:
        return replace(
            dataset, feature_names=tuple(f for f in dataset.feature_names if f not in dropped)
        )

    @staticmethod
    def _reports_in_order(**reports: EvalReportPayload) -> list[EvalReportPayload]:
        """Aggregator ``combine``: the parent evaluation reports as a list, in wiring order."""
        return list(reports.values())
