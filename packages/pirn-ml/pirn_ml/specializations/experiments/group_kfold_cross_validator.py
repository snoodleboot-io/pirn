"""``GroupKFoldCrossValidator`` — K-fold cross-validation that keeps all
samples from the same group in the same fold.

Prevents data leakage when samples within a group are correlated (e.g.
multiple records for the same patient or user).

Algorithm:
    1. Receive ``dataset`` (DatasetPayload), ``algorithm``, ``metrics``,
       ``group_column``, and ``k`` via process().
    2. Validate all inputs.
    3. Partition the rows with
       :class:`~pirn_ml.data_prep.group_cross_validator.GroupCrossValidator`:
       every group of ``group_column`` lies wholly inside one fold's test
       partition and never in that fold's train partition. Index the folds via
       :meth:`~pirn_ml.specializations.experiments.kfold_validator_base.KFoldValidatorBase._extract_folds`.
    4. Wire Trainer + Evaluator per fold (shared wiring in
       :class:`~pirn_ml.specializations.experiments.kfold_validator_base.KFoldValidatorBase`).
    5. Aggregate per-fold metrics and return an EvalMetadata.

Math:
    mean_metric = sum(fold_metric) / k  for each metric

References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.parameter import Parameter

from pirn_ml.data_prep.group_cross_validator import GroupCrossValidator
from pirn_ml.specializations.experiments.kfold_validator_base import (
    KFoldValidatorBase,
)
from pirn_ml.types.dataset_payload import DatasetPayload
from pirn_ml.types.eval_metadata import EvalMetadata
from pirn_ml.types.eval_metrics import EvalMetrics
from pirn_ml.types.eval_report_payload import EvalReportPayload
from pirn_ml.types.split_manifest import SplitManifest


@KnotFactory.knot
async def _aggregate_group_kfold_reports(
    reports: list[EvalReportPayload],
    folds: tuple[SplitManifest, ...],
    algorithm: str,
    dataset_name: str,
    k: int,
    group_column: str,
) -> EvalReportPayload:
    per_fold = [
        {name: float(value) for name, value in report.data.scores.items()} for report in reports
    ]
    if not per_fold:
        aggregated: dict[str, float] = {}
    else:
        names = per_fold[0].keys()
        aggregated = {
            name: sum(fold[name] for fold in per_fold) / float(len(per_fold)) for name in names
        }
    return EvalReportPayload(
        metadata=EvalMetadata(
            model_id=f"{algorithm}:group_kfold-{k}",
            dataset_name=dataset_name,
            evaluated_at=datetime.now(UTC),
        ),
        data=EvalMetrics(
            scores=MappingProxyType(aggregated),
            details=MappingProxyType(
                {
                    "k": k,
                    "group_column": group_column,
                    "algorithm": algorithm,
                    "per_fold_metrics": per_fold,
                    "fold_test_row_selection": [fold.test.row_indices.identity() for fold in folds],
                }
            ),
        ),
    )


class GroupKFoldCrossValidator(KFoldValidatorBase):
    """K-fold CV that preserves group integrity across folds."""

    def __init__(
        self,
        *,
        dataset: Knot,
        algorithm: Knot | str,
        metrics: Knot | Sequence[str],
        group_column: Knot | str,
        k: Knot | int = 5,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            dataset=dataset,
            algorithm=algorithm,
            metrics=metrics,
            group_column=group_column,
            k=k,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        dataset: DatasetPayload,
        algorithm: str = "",
        metrics: Sequence[str] = (),
        group_column: str = "",
        k: int = 5,
        **_: Any,
    ) -> Any:
        """Run group K-fold cross-validation and return an EvalMetadata with mean metrics.

        Args:
            dataset: DatasetPayload whose ``group_column`` values define the groups.
            algorithm: Non-empty algorithm name string.
            metrics: Non-empty sequence of metric name strings.
            group_column: Non-empty column name that identifies groups.
            k: Number of folds; must be an int >= 2.

        Returns:
            EvalReportPayload with averaged per-fold metrics and group_column recorded
            in details.

        Raises:
            TypeError: If dataset is not a DatasetPayload.
            ValueError: If any input fails validation.
            TypeError: If any fold evaluator does not return an EvalReportPayload.
        """
        if not isinstance(dataset, DatasetPayload):
            raise TypeError("GroupKFoldCrossValidator: dataset must be a DatasetPayload")
        if not isinstance(k, int):
            raise TypeError("GroupKFoldCrossValidator: k must be an int")
        if k < 2:
            raise ValueError("GroupKFoldCrossValidator: k must be >= 2")
        if not isinstance(group_column, str) or not group_column:
            raise ValueError("GroupKFoldCrossValidator: group_column must be a non-empty string")
        if not isinstance(algorithm, str) or not algorithm:
            raise ValueError("GroupKFoldCrossValidator: algorithm must be a non-empty string")
        metric_tuple = tuple(metrics)
        if not metric_tuple:
            raise ValueError("GroupKFoldCrossValidator: metrics must be non-empty")
        for metric in metric_tuple:
            if not isinstance(metric, str) or not metric:
                raise ValueError(
                    "GroupKFoldCrossValidator: every metric name must be a non-empty string"
                )
        dataset_node = Parameter(
            "dataset", DatasetPayload, default=dataset, _config=KnotConfig(id="dataset")
        )
        folds_node = GroupCrossValidator(
            dataset=dataset_node, group_column=group_column, k=k, _config=KnotConfig(id="folds")
        )
        fold_nodes = self._extract_folds(folds_node, k)
        eval_nodes = self._wire_folds(fold_nodes, algorithm, metric_tuple)
        algorithm_node = Parameter(
            "algorithm", str, default=algorithm, _config=KnotConfig(id="algorithm")
        )
        dataset_name_node = Parameter(
            "dataset_name",
            str,
            default=dataset.metadata.name,
            _config=KnotConfig(id="dataset_name"),
        )
        k_node = Parameter("k", int, default=k, _config=KnotConfig(id="k"))
        group_column_node = Parameter(
            "group_column", str, default=group_column, _config=KnotConfig(id="group_column")
        )
        collected = self._collect(eval_nodes, collect_id="collect-reports")
        return _aggregate_group_kfold_reports(
            reports=collected,
            folds=folds_node,
            algorithm=algorithm_node,
            dataset_name=dataset_name_node,
            k=k_node,
            group_column=group_column_node,
            _config=KnotConfig(id="aggregate"),
        )
