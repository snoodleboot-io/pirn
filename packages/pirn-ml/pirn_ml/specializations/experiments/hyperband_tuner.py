"""``HyperbandTuner`` — successive-halving hyperparameter optimisation.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``. Successive halving trains many configurations for a
few iterations, retains the top half, and repeats until one survives; that
needs a model that supports partial fits and a per-round scorer. A single
random search labelled with a round count would not be Hyperband, so it is not
produced.

Algorithm:
    1. Receive ``split`` (SplitManifest), ``algorithm``, ``search_space``,
       ``primary_metric``, ``max_configs``, and ``random_seed`` via process().
    2. Validate all inputs.
    3. Raise ``NotImplementedError``.

References:
    - Li et al. (2017) Hyperband: A Novel Bandit-Based Approach to Hyperparameter Optimization.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.nodes.sub_tapestry import SubTapestry

from pirn_ml.types.split_manifest import SplitManifest


class HyperbandTuner(SubTapestry):
    """Successive-halving search (not implemented; raises)."""

    def __init__(
        self,
        *,
        split: Knot,
        algorithm: Knot | str,
        search_space: Knot | Mapping[str, Sequence[Any]],
        primary_metric: Knot | str,
        max_configs: Knot | int = 16,
        random_seed: Knot | int = 42,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            algorithm=algorithm,
            search_space=search_space,
            primary_metric=primary_metric,
            max_configs=max_configs,
            random_seed=random_seed,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        algorithm: str = "",
        search_space: Mapping[str, Sequence[Any]] | None = None,
        primary_metric: str = "",
        max_configs: int = 16,
        random_seed: int = 42,
        **_: Any,
    ) -> Any:
        """Validate inputs, then raise ``NotImplementedError`` (successive halving pending).

        Args:
            split: SplitManifest used for candidate training and evaluation.
            algorithm: Non-empty algorithm name string.
            search_space: Non-empty mapping of hyperparameter name to candidate values.
            primary_metric: Non-empty metric name to optimise.
            max_configs: Maximum initial configurations; must be an int >= 1.
            random_seed: Seed for deterministic sampling.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If any input fails validation.
            TypeError: If max_configs or random_seed is not an int.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(algorithm, str) or not algorithm:
            raise ValueError("HyperbandTuner: algorithm must be a non-empty string")
        ss = search_space or {}
        if not isinstance(ss, Mapping) or not ss:
            raise ValueError("HyperbandTuner: search_space must be a non-empty Mapping")
        if not isinstance(primary_metric, str) or not primary_metric:
            raise ValueError("HyperbandTuner: primary_metric must be a non-empty string")
        if not isinstance(max_configs, int):
            raise TypeError("HyperbandTuner: max_configs must be an int")
        if max_configs < 1:
            raise ValueError("HyperbandTuner: max_configs must be >= 1")
        if not isinstance(random_seed, int):
            raise TypeError("HyperbandTuner: random_seed must be an int")
        raise NotImplementedError(
            "HyperbandTuner: successive halving needs a model with partial-fit support and a "
            "per-round scorer (e.g. optuna HyperbandPruner); a single random search is not "
            "substituted, so no synthetic result is produced"
        )
