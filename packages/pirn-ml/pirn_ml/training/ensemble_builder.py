"""``EnsembleBuilder`` — combine multiple :class:`ModelManifest` parents
into a meta-model reference.

Not implemented yet. ``process()`` validates the strategy and the child
manifests and then raises ``NotImplementedError``. The real knot will fit a
stacking / blending / voting meta-learner over the children. A manifest whose
id merely hashes the children is not an ensemble, so none is produced.

Algorithm:
    1. The constructor wires the caller's model knots behind a single
       internal :class:`~pirn.nodes.aggregator.Aggregator` that combines
       them, in the caller's order, into one ``tuple[ModelManifest, ...]``
       parent named ``models``.
    2. ``process()`` receives that resolved tuple directly (Rule 2) and
       validates it has at least two elements, all ``ModelManifest``.
    3. Validate the strategy is one of the known ensemble strategies.
    4. Raise ``NotImplementedError``.

References:
    - Wolpert (1992) Stacked Generalization.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.nodes.aggregator import Aggregator

from pirn_ml.types.model_manifest import ModelManifest


class EnsembleBuilder(Knot):
    """Stack / blend multiple :class:`ModelManifest`s into a meta-learner."""

    valid_strategies: ClassVar[frozenset[str]] = frozenset({"stacking", "blending", "voting"})

    def __init__(
        self,
        *,
        models: Sequence[Knot],
        strategy: Knot | str = "stacking",
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        numbered = {f"model_{i}": model for i, model in enumerate(models)}
        models_node = Aggregator(
            combine=EnsembleBuilder._order_models,
            _config=KnotConfig(id=f"{_config.id}:models"),
            **numbered,
        )
        super().__init__(
            models=models_node,
            strategy=strategy,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        models: tuple[ModelManifest, ...] = (),
        strategy: str = "stacking",
        **_: Any,
    ) -> ModelManifest:
        """Combine resolved child ModelManifest inputs into a meta-learner ModelManifest.

        Args:
            models: Child ModelManifests in constructor order.
            strategy: Ensemble strategy; must be one of ``valid_strategies``.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If strategy is not valid or fewer than two models provided.
            TypeError: If any element of ``models`` is not a ModelManifest.
            NotImplementedError: Always, once inputs validate; a real ensemble needs a
                fitted meta-learner over the child models.
        """
        if strategy not in self.valid_strategies:
            raise ValueError(
                f"EnsembleBuilder: strategy must be one of {sorted(self.valid_strategies)}"
            )
        for child in models:
            if not isinstance(child, ModelManifest):
                raise TypeError("EnsembleBuilder: every model must resolve to a ModelManifest")
        if len(models) < 2:
            raise ValueError("EnsembleBuilder: at least two models are required")
        raise NotImplementedError(
            "EnsembleBuilder: a real ensemble needs a meta-learner fitted over the child "
            "models' predictions; no synthetic result is produced"
        )

    @staticmethod
    def _order_models(**kwargs: Any) -> tuple[Any, ...]:
        """Order ``model_<n>`` kwargs by their numeric index (Aggregator combine callback)."""
        indexed = [(int(key.split("_", 1)[1]), value) for key, value in kwargs.items()]
        return tuple(value for _, value in sorted(indexed))
