"""``FeatureStoreReaderKnot`` — internal core knot that pulls feature
rows from a :class:`FeatureStoreProvider` keyed by entity primary keys
and joins the resulting feature names onto every partition of a
:class:`SplitManifest`.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs a feature-store lookup keyed by the entity keys in the partition rows, joining the returned values onto each row.
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.feature_store_provider import FeatureStoreProvider
from pirn_ml.types.split_manifest import SplitManifest


class FeatureStoreReaderKnot(Knot):
    """Read features from a feature store and join names onto a split; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        split: Knot,
        feature_store: Knot | FeatureStoreProvider,
        entity_keys: Knot | Sequence[str],
        feature_names: Knot | Sequence[str],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            feature_store=feature_store,
            entity_keys=entity_keys,
            feature_names=feature_names,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        feature_store: FeatureStoreProvider | None = None,
        entity_keys: Sequence[str] = (),
        feature_names: Sequence[str] = (),
        **_: Any,
    ) -> SplitManifest:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            split: SplitManifest whose partitions receive the joined feature names.
            feature_store: FeatureStoreProvider to probe.
            entity_keys: Non-empty sequence of entity key names.
            feature_names: Non-empty sequence of feature names to join.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If feature_store is not a FeatureStoreProvider.
            ValueError: If entity_keys or feature_names are empty.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(feature_store, FeatureStoreProvider):
            raise TypeError("FeatureStoreReaderKnot: feature_store must be a FeatureStoreProvider")
        entity_key_tuple = tuple(entity_keys)
        if not entity_key_tuple:
            raise ValueError("FeatureStoreReaderKnot: entity_keys must be non-empty")
        feature_name_tuple = tuple(feature_names)
        if not feature_name_tuple:
            raise ValueError("FeatureStoreReaderKnot: feature_names must be non-empty")
        raise NotImplementedError(
            "FeatureStoreReaderKnot: real implementation needs a feature-store lookup keyed by the "
            "entity keys in the partition rows, joining the returned values onto each row; no "
            "synthetic result is produced"
        )
