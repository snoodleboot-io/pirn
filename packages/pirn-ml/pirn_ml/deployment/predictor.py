"""``Predictor`` — load a registered model and emit predictions for a feature set.

Not implemented yet. ``process()`` validates ``model_id`` and then raises
``NotImplementedError``. The real knot will look the model up in the lineage
store, deserialise the artifact from the object store and run inference over
the feature rows. Concrete subclasses override :meth:`process`. No synthetic
predictions are produced.

Algorithm:
    1. Receive ``model_id`` (str), ``features`` (iterable of row dicts),
       ``lineage`` (LineageStore), and ``store`` (ObjectStore) via process().
    2. Validate that model_id is a non-empty string.
    3. Raise ``NotImplementedError``.

References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from pirn.connectors.object_store import ObjectStore
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.lineage_store import LineageStore


class Predictor(Knot):
    """Score a batch of features against a registered model id."""

    def __init__(
        self,
        *,
        model_id: Knot | str,
        features: Knot,
        lineage: Knot | LineageStore,
        store: Knot | ObjectStore,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model_id=model_id,
            features=features,
            lineage=lineage,
            store=store,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model_id: str,
        features: Iterable[Mapping[str, Any]],
        lineage: LineageStore,
        store: ObjectStore | None = None,
        **_: Any,
    ) -> list[Any]:
        """Score each feature row with the registered model; the base class validates, then raises.

        Args:
            model_id: Non-empty string identifying the registered model.
            features: Iterable of feature row dicts to score.
            lineage: LineageStore used to fetch lineage for the model.
            store: ObjectStore the real implementation loads the artifact from.

        Returns:
            Never returns in the base class; subclasses return one prediction per row.

        Raises:
            ValueError: If model_id resolves to an empty string.
            NotImplementedError: Always in the base class, once inputs validate.
        """
        if not isinstance(model_id, str) or not model_id:
            raise ValueError("Predictor: model_id must resolve to a non-empty string")
        raise NotImplementedError(
            "Predictor: real inference must load the model artifact from the object store and "
            "run its predict function; no synthetic predictions are produced"
        )
