"""``HyperparamSearch`` — grid / random search over an algorithm's
hyperparameter space.

The enumeration of candidates is real (grid: the full cartesian product;
random: a seeded shuffled sample of up to ``n_trials``). Scoring a
candidate is not: ``_score_candidate`` is a hook that concrete subclasses
override with a real fit/score loop, and the base hook raises
``NotImplementedError``. The ``bayesian`` strategy is not implemented and
raises ``NotImplementedError`` rather than silently running a random search.
No synthetic score is produced.

Algorithm:
    1. Receive split, algorithm, search_space, strategy, n_trials, and random_seed via process().
    2. Validate all inputs.
    3. Enumerate candidates (grid: all combos; random: shuffled sample up to n_trials).
    4. Score each candidate via ``_score_candidate`` (subclass hook).
    5. Select the highest-scoring candidate and return its ModelManifest.

References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import random
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class HyperparamSearch(Knot):
    """Emit the best-scoring configuration from an enumerated search space.

    The returned :class:`ModelManifest` references the winning hyperparameter
    configuration (its ``model_id`` is a digest of algorithm, candidate,
    strategy and train split); it is not a trained artifact.
    """

    valid_strategies: ClassVar[frozenset[str]] = frozenset({"grid", "random", "bayesian"})

    def __init__(
        self,
        *,
        split: Knot,
        algorithm: Knot | str,
        search_space: Knot | Mapping[str, Sequence[Any]],
        strategy: Knot | str = "grid",
        n_trials: Knot | int = 10,
        random_seed: Knot | int = 42,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            algorithm=algorithm,
            search_space=search_space,
            strategy=strategy,
            n_trials=n_trials,
            random_seed=random_seed,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        algorithm: str,
        search_space: Mapping[str, Sequence[Any]],
        strategy: str = "grid",
        n_trials: int = 10,
        random_seed: int = 42,
        **_: Any,
    ) -> ModelManifest:
        """Enumerate and score candidates from the search space using the configured strategy and return the best ModelManifest.

        Args:
            split: SplitManifest whose train partition metadata is used to derive
                the deterministic model_id for the winning candidate.
            algorithm: Non-empty algorithm name string.
            search_space: Non-empty mapping of hyperparameter name to candidate values.
            strategy: Search strategy; must be one of ``valid_strategies`` (``"bayesian"`` raises).
            n_trials: Maximum candidates to evaluate (for random/bayesian); must be >= 1.
            random_seed: Seed for deterministic candidate shuffling.

        Returns:
            ModelManifest referencing the highest-scoring candidate hyperparameter set.

        Raises:
            ValueError: If inputs fail validation.
            TypeError: If n_trials or random_seed are not ints.
            NotImplementedError: If ``strategy`` is ``"bayesian"``, or the subclass does
                not override ``_score_candidate``.
        """
        if not isinstance(algorithm, str) or not algorithm:
            raise ValueError("HyperparamSearch: algorithm must be a non-empty string")
        if not isinstance(search_space, Mapping) or not search_space:
            raise ValueError("HyperparamSearch: search_space must be a non-empty Mapping")
        for name, values in search_space.items():
            if not isinstance(name, str) or not name:
                raise ValueError("HyperparamSearch: search_space keys must be non-empty strings")
            if not isinstance(values, Sequence) or isinstance(values, str):
                raise TypeError(
                    f"HyperparamSearch: search_space[{name!r}] must be a non-string Sequence"
                )
            if len(values) == 0:
                raise ValueError(f"HyperparamSearch: search_space[{name!r}] must be non-empty")
        if strategy not in self.valid_strategies:
            raise ValueError(
                f"HyperparamSearch: strategy must be one of {sorted(self.valid_strategies)}"
            )
        if not isinstance(n_trials, int):
            raise TypeError("HyperparamSearch: n_trials must be an int")
        if n_trials < 1:
            raise ValueError("HyperparamSearch: n_trials must be >= 1")
        if not isinstance(random_seed, int):
            raise TypeError("HyperparamSearch: random_seed must be an int")
        frozen_space = MappingProxyType({k: tuple(v) for k, v in search_space.items()})
        candidates = self._enumerate(frozen_space, strategy, n_trials, random_seed)
        best = self._best_candidate(candidates, random_seed)
        model_id = self._derive_model_id(split, best, algorithm, strategy)
        return ModelManifest(
            model_id=model_id,
            algorithm=algorithm,
            hyperparameters=MappingProxyType(dict(best)),
            feature_names=split.train.feature_names,
            target_name=split.train.target_name,
            created_at=datetime.now(UTC),
        )

    def _enumerate(
        self,
        search_space: Mapping[str, tuple[Any, ...]],
        strategy: str,
        n_trials: int,
        random_seed: int,
    ) -> list[dict[str, Any]]:
        names: list[str] = list(search_space.keys())
        value_lists: list[tuple[Any, ...]] = [search_space[n] for n in names]
        if strategy == "grid":
            return [
                dict(zip(names, combo, strict=False)) for combo in itertools.product(*value_lists)
            ]
        if strategy == "bayesian":
            raise NotImplementedError(
                "HyperparamSearch: strategy 'bayesian' needs a surrogate-model optimizer "
                "(e.g. optuna or scikit-optimize); it is not silently replaced by random search"
            )
        rng = random.Random(random_seed)
        full: list[dict[str, Any]] = [
            dict(zip(names, combo, strict=False)) for combo in itertools.product(*value_lists)
        ]
        rng.shuffle(full)
        return full[:n_trials]

    def _best_candidate(self, candidates: list[dict[str, Any]], random_seed: int) -> dict[str, Any]:
        scored = [(self._score_candidate(c, random_seed), c) for c in candidates]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return scored[0][1]

    def _score_candidate(self, candidate: Mapping[str, Any], random_seed: int) -> float:
        """Score one candidate; subclasses must override with a real fit/score loop.

        Raises:
            NotImplementedError: Always in the base class.
        """
        raise NotImplementedError(
            "HyperparamSearch: the base class has no scoring backend; a concrete subclass "
            "must override _score_candidate to fit on the train split and score on a "
            "validation split; no synthetic result is produced"
        )

    def _derive_model_id(
        self, split: SplitManifest, candidate: Mapping[str, Any], algorithm: str, strategy: str
    ) -> str:
        payload = json.dumps(
            {
                "algorithm": algorithm,
                "candidate": dict(candidate),
                "strategy": strategy,
                "train_name": split.train.name,
                "train_row_count": split.train.row_count,
            },
            sort_keys=True,
            default=str,
        )
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        return f"{algorithm}:{strategy}:{digest[:16]}"
