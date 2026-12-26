"""``ArtifactRemover`` — ICA-based artifact removal.

Not implemented yet. It will decompose the signal with ICA (infomax /
fastica / picard), identify artifact components and reconstruct the signal
without them. ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Hyvarinen & Oja (2000) Independent Component Analysis.
    - sklearn FastICA: https://scikit-learn.org/stable/modules/generated/sklearn.decomposition.FastICA.html
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_health.types.health_signal_payload import HealthSignalPayload


class ArtifactRemover(Knot):
    """Remove EOG/ECG/muscle artifacts from a signal payload. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        signal: Knot | HealthSignalPayload,
        n_components: Knot | int,
        method: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            signal=signal,
            n_components=n_components,
            method=method,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        signal: HealthSignalPayload,
        n_components: int,
        method: str,
        **_: Any,
    ) -> HealthSignalPayload:
        """Apply ICA-based artifact removal to the signal payload and return cleaned HealthSignalPayload.

        Args:
            signal: The HealthSignalPayload to clean.
            n_components: Number of ICA components to use (positive int).
            method: ICA algorithm; one of 'infomax', 'fastica', 'picard'.
                    Note: sklearn FastICA is used regardless of the method value.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If signal is not a HealthSignalPayload or n_components is not int.
            ValueError: If n_components is not positive or method is invalid.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(signal, HealthSignalPayload):
            raise TypeError("ArtifactRemover: signal must be a HealthSignalPayload")
        if not isinstance(n_components, int):
            raise TypeError("ArtifactRemover: n_components must be int")
        if n_components <= 0:
            raise ValueError("ArtifactRemover: n_components must be positive")
        if method not in ("infomax", "fastica", "picard"):
            raise ValueError("ArtifactRemover: method must be one of infomax/fastica/picard")

        raise NotImplementedError(
            "ArtifactRemover: real implementation needs ICA with artifact-component "
            "identification and exclusion (for example MNE ICA); no synthetic result is produced"
        )
