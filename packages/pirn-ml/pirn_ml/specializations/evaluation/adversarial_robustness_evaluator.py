"""``AdversarialRobustnessEvaluator`` — SubTapestry that applies FGSM or
PGD perturbations to inputs and evaluates model accuracy under attack.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs an attack implementation (FGSM / PGD, e.g. foolbox or torchattacks) and the fitted model to score clean and adversarial accuracy.
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class AdversarialRobustnessEvaluator(Knot):
    """Evaluate model accuracy under FGSM or PGD adversarial perturbations; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        attack: Knot | str = "fgsm",
        epsilon: Knot | float = 0.1,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            split=split,
            attack=attack,
            epsilon=epsilon,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        split: SplitManifest,
        attack: str = "fgsm",
        epsilon: float = 0.1,
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest reference to evaluate under attack.
            split: SplitManifest whose test partition is used for adversarial evaluation.
            attack: Attack method; must be one of {"fgsm", "pgd"}.
            epsilon: Perturbation magnitude; must be a positive float.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If attack is invalid or epsilon is not positive.
            NotImplementedError: Always, once inputs validate.
        """
        allowed = {"fgsm", "pgd"}
        if attack not in allowed:
            raise ValueError(
                f"AdversarialRobustnessEvaluator: attack must be one of {allowed}, got {attack!r}"
            )
        if not isinstance(epsilon, (int, float)) or epsilon <= 0.0:
            raise ValueError("AdversarialRobustnessEvaluator: epsilon must be a positive number")
        raise NotImplementedError(
            "AdversarialRobustnessEvaluator: real implementation needs an attack implementation (FGSM "
            "/ PGD, e.g. foolbox or torchattacks) and the fitted model to score clean and adversarial "
            "accuracy; no synthetic result is produced"
        )
