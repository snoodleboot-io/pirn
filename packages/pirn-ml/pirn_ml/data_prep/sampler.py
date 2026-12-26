"""``Sampler`` — subsample a :class:`DatasetManifest` reference.

The sample is real at the row-index level. A seeded draw (``random.Random``)
without replacement picks ``n`` (or ``fraction`` of) the source row positions;
the output :class:`DatasetManifest` records them in ``row_indices`` (sorted
positions into the source) and its ``row_count``. Rows themselves are not
loaded. The same ``random_seed`` always yields the same sample.

Stratified sampling needs the column's per-row values, which a manifest does
not carry, so passing ``stratify_column`` raises ``NotImplementedError``
instead of being silently ignored.

Algorithm:
    1. Receive ``dataset``, ``n``, ``fraction``, ``stratify_column``, and
       ``random_seed`` via process().
    2. Validate that exactly one of ``n`` or ``fraction`` is provided.
    3. Raise ``NotImplementedError`` if ``stratify_column`` is set.
    4. Compute the sample size: min(n, total), or max(1, int(total * fraction)).
    5. Draw that many row positions with ``random.Random(random_seed)``.

References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.dataset_manifest import DatasetManifest


class Sampler(Knot):
    """Reduce an :class:`DatasetManifest` to ``n`` rows or ``fraction`` of rows."""

    def __init__(
        self,
        *,
        dataset: Knot,
        n: Knot | int | None = None,
        fraction: Knot | float | None = None,
        stratify_column: Knot | str | None = None,
        random_seed: Knot | int = 42,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            dataset=dataset,
            n=n,
            fraction=fraction,
            stratify_column=stratify_column,
            random_seed=random_seed,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        dataset: DatasetManifest,
        n: int | None = None,
        fraction: float | None = None,
        stratify_column: str | None = None,
        random_seed: int = 42,
        **_: Any,
    ) -> DatasetManifest:
        """Reduce the dataset reference row count to the configured n or fraction and return the sampled reference.

        Args:
            dataset: DatasetManifest reference to downsample.
            n: Absolute row count ceiling; mutually exclusive with fraction.
            fraction: Fraction of rows to keep in (0, 1]; mutually exclusive with n.
            stratify_column: Must be ``None``; stratified sampling is not implemented.
            random_seed: Seed of the draw; the same seed yields the same sample.

        Returns:
            DatasetManifest whose ``row_indices`` name the sampled source rows.

        Raises:
            ValueError: If both or neither of n/fraction are provided, or values are out of range.
            TypeError: If n, fraction, or random_seed have wrong types.
            NotImplementedError: If ``stratify_column`` is given.
        """
        if (n is None) == (fraction is None):
            raise ValueError("Sampler: provide exactly one of n or fraction")
        if n is not None:
            if not isinstance(n, int):
                raise TypeError("Sampler: n must be an int")
            if n <= 0:
                raise ValueError("Sampler: n must be positive")
        if fraction is not None:
            if not isinstance(fraction, (int, float)):
                raise TypeError("Sampler: fraction must be numeric")
            if fraction <= 0.0 or fraction > 1.0:
                raise ValueError("Sampler: fraction must be in (0, 1]")
        if stratify_column is not None and (
            not isinstance(stratify_column, str) or not stratify_column
        ):
            raise ValueError("Sampler: stratify_column must be a non-empty string")
        if not isinstance(random_seed, int):
            raise TypeError("Sampler: random_seed must be an int")
        if stratify_column is not None:
            raise NotImplementedError(
                "Sampler: stratified sampling needs the per-row values of the stratify column, "
                "which a DatasetManifest does not carry; the column is not silently ignored"
            )
        total = int(dataset.row_count)
        if n is not None:
            sample_size = min(n, total)
        else:
            sample_size = max(1, int(total * (fraction or 0.0)))
        picked = tuple(sorted(random.Random(random_seed).sample(range(total), sample_size)))
        source_rows = (
            tuple(dataset.row_indices[row] for row in picked) if dataset.row_indices else picked
        )
        return DatasetManifest(
            name=f"{dataset.name}:sampled",
            feature_names=dataset.feature_names,
            target_name=dataset.target_name,
            row_count=len(source_rows),
            source_uri=dataset.source_uri,
            fetched_at=datetime.now(UTC),
            row_indices=source_rows,
        )
