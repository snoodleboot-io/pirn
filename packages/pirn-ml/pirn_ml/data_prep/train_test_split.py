"""``TrainTestSplit`` — partition a :class:`DatasetManifest` into train / val / test
references.

The split is real at the row-index level. A seeded shuffle (``random.Random``)
of the source row positions assigns each row to exactly one partition; each
output :class:`DatasetManifest` records its members in ``row_indices`` (sorted
positions into the source) and its ``row_count``. Rows themselves are not
loaded: downstream knots resolve the partitions by indexing the source with
``row_indices``. The same ``random_seed`` always yields the same split.

Algorithm:
    1. Receive ``dataset``, ``test_fraction``, ``validation_fraction``, and
       ``random_seed`` via process().
    2. Validate fraction ranges and that their sum is < 1.
    3. Shuffle the row positions with ``random.Random(random_seed)``.
    4. Take ``ceil(total * test_fraction)`` rows for test, likewise for
       validation, and the rest for train.
    5. Wrap the three index-bearing DatasetManifests in a SplitManifest.

References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

import math
import random
from datetime import UTC, datetime
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.dataset_payload import DatasetPayload
from pirn_ml.types.split_manifest import SplitManifest


class TrainTestSplit(Knot):
    """Compute logical train/validation/test :class:`SplitManifest` from a dataset."""

    def __init__(
        self,
        *,
        dataset: Knot,
        test_fraction: Knot | float = 0.2,
        validation_fraction: Knot | float = 0.0,
        random_seed: Knot | int = 42,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            dataset=dataset,
            test_fraction=test_fraction,
            validation_fraction=validation_fraction,
            random_seed=random_seed,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        dataset: DatasetManifest | DatasetPayload,
        test_fraction: float = 0.2,
        validation_fraction: float = 0.0,
        random_seed: int = 42,
        **_: Any,
    ) -> SplitManifest:
        """Partition the dataset reference into train, test, and optional validation splits and return a SplitManifest.

        Args:
            dataset: DatasetManifest reference to partition.
            test_fraction: Fraction of rows for the test partition; must be in (0, 1).
            validation_fraction: Fraction of rows for the validation partition; must be in [0, 1).
            random_seed: Seed of the row shuffle; the same seed yields the same split.

        Returns:
            SplitManifest whose partitions carry disjoint ``row_indices`` covering every source row.

        Raises:
            TypeError: If fraction or seed args have wrong types.
            ValueError: If dataset.row_count is negative or fractions exceed dataset size.
        """
        if isinstance(dataset, DatasetPayload):
            dataset = dataset.metadata
        if not isinstance(test_fraction, (int, float)):
            raise TypeError("TrainTestSplit: test_fraction must be numeric")
        if not isinstance(validation_fraction, (int, float)):
            raise TypeError("TrainTestSplit: validation_fraction must be numeric")
        if test_fraction <= 0.0 or test_fraction >= 1.0:
            raise ValueError("TrainTestSplit: test_fraction must be in (0, 1)")
        if validation_fraction < 0.0 or validation_fraction >= 1.0:
            raise ValueError("TrainTestSplit: validation_fraction must be in [0, 1)")
        if test_fraction + validation_fraction >= 1.0:
            raise ValueError("TrainTestSplit: test_fraction + validation_fraction must be < 1")
        if not isinstance(random_seed, int):
            raise TypeError("TrainTestSplit: random_seed must be an int")
        total = int(dataset.row_count)
        if total < 0:
            raise ValueError("TrainTestSplit: dataset.row_count must be non-negative")
        positions = list(range(total))
        random.Random(random_seed).shuffle(positions)
        test_count = max(1, math.ceil(total * float(test_fraction)))
        validation_count = (
            max(1, math.ceil(total * float(validation_fraction)))
            if validation_fraction > 0.0
            else 0
        )
        if test_count + validation_count >= total:
            raise ValueError("TrainTestSplit: requested fractions exceed dataset size")
        test_rows = tuple(sorted(positions[:test_count]))
        validation_rows = tuple(sorted(positions[test_count : test_count + validation_count]))
        train_rows = tuple(sorted(positions[test_count + validation_count :]))
        now = datetime.now(UTC)
        return SplitManifest(
            train=self._mk(dataset, "train", train_rows, now),
            test=self._mk(dataset, "test", test_rows, now),
            validation=(
                self._mk(dataset, "validation", validation_rows, now) if validation_rows else None
            ),
        )

    def _mk(
        self,
        source: DatasetManifest,
        partition: str,
        rows: tuple[int, ...],
        fetched_at: datetime,
    ) -> DatasetManifest:
        # Positions are relative to the source; a source that is itself a
        # partition maps them back onto its own row_indices.
        source_rows = tuple(source.row_indices[row] for row in rows) if source.row_indices else rows
        return DatasetManifest(
            name=f"{source.name}:{partition}",
            feature_names=source.feature_names,
            target_name=source.target_name,
            row_count=len(rows),
            source_uri=source.source_uri,
            fetched_at=fetched_at,
            row_indices=source_rows,
        )
