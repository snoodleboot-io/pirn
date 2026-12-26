"""``SourceLocalizer`` — localise neural sources from sensor signals.

Not implemented yet. It will estimate source activity with the chosen
inverse method (MNE / dSPM / sLORETA / beamformer). ``process()`` validates
its inputs and then raises ``NotImplementedError``; no synthetic result is
produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - MNE inverse solutions: https://mne.tools/stable/auto_tutorials/inverse/
    - Pascual-Marqui (2002) Standardized Low-Resolution Brain Electromagnetic Tomography (sLORETA).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_health.types.health_signal_payload import HealthSignalPayload


class SourceLocalizer(Knot):
    """Estimate source-space activations from sensor-space signals. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        signal: Knot | HealthSignalPayload,
        method: Knot | str,
        source_labels: Knot | Sequence[str],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            signal=signal,
            method=method,
            source_labels=source_labels,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        signal: HealthSignalPayload,
        method: str,
        source_labels: Sequence[str],
        **_: Any,
    ) -> Mapping[str, float]:
        """Estimate source-space activations from the sensor signal.

        Args:
            signal: The sensor-space HealthSignalPayload to invert.
            method: Inverse solution method; one of 'mne', 'dspm', 'sloreta', 'beamformer'.
            source_labels: Sequence of source region label strings.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If signal is not HealthSignalPayload or source_labels is not list/tuple of strings.
            ValueError: If method is not a valid inverse method.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(signal, HealthSignalPayload):
            raise TypeError("SourceLocalizer: signal must be a HealthSignalPayload")
        if method not in ("mne", "dspm", "sloreta", "beamformer"):
            raise ValueError("SourceLocalizer: method must be one of mne/dspm/sloreta/beamformer")
        if not isinstance(source_labels, (list, tuple)):
            raise TypeError("SourceLocalizer: source_labels must be list/tuple")
        for label in source_labels:
            if not isinstance(label, str):
                raise TypeError("SourceLocalizer: every source label must be a string")

        raise NotImplementedError(
            "SourceLocalizer: real implementation needs a forward model and an inverse method "
            "(for example MNE-Python minimum-norm estimates); no synthetic result is produced"
        )
