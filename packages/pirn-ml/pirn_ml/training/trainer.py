"""``Trainer`` — train one model on a :class:`SplitManifest.train` slice.

``Trainer`` is a base class: it validates its inputs and then raises
``NotImplementedError``. Concrete subclasses override :meth:`process` to
fit the configured algorithm on the train split and return a
:class:`ModelManifest` carrying a real artifact id. No concrete trainer
ships in ``pirn_ml.training``; no synthetic model id is ever produced.

Algorithm:
    1. Receive ``split`` (SplitManifest), ``algorithm`` (str), and
       ``hyperparameters`` (Mapping | None) via process().
    2. Validate algorithm is non-empty and hyperparameters, if given, is a Mapping.
    3. Raise ``NotImplementedError`` (subclasses replace this with the fit).

References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class Trainer(Knot):
    """Base trainer; subclasses fit the model and return a :class:`ModelManifest`."""

    def __init__(
        self,
        *,
        split: Knot,
        algorithm: Knot | str,
        hyperparameters: Knot | Mapping[str, Any] | None = None,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            algorithm=algorithm,
            hyperparameters=hyperparameters,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        algorithm: str,
        hyperparameters: Mapping[str, Any] | None = None,
        **_: Any,
    ) -> ModelManifest:
        """Fit ``algorithm`` on the train split; the base class validates inputs, then raises.

        Args:
            split: SplitManifest whose train partition is fitted.
            algorithm: Non-empty algorithm name string.
            hyperparameters: Optional mapping of hyperparameter name to value.

        Returns:
            Never returns in the base class; subclasses return a ModelManifest.

        Raises:
            ValueError: If algorithm is empty.
            TypeError: If hyperparameters is not a Mapping when provided.
            NotImplementedError: Always in the base class, once inputs validate.
        """
        if not isinstance(algorithm, str) or not algorithm:
            raise ValueError("Trainer: algorithm must be a non-empty string")
        if hyperparameters is not None and not isinstance(hyperparameters, Mapping):
            raise TypeError("Trainer: hyperparameters must be a Mapping[str, Any]")
        raise NotImplementedError(
            "Trainer: the base class has no fitting backend; a concrete subclass must override "
            "process to fit the algorithm on split.train and return a ModelManifest with a real "
            "artifact id; no synthetic result is produced"
        )
