"""``EEGMontageApplier`` — apply electrode montage (re-reference, set channel positions) to EEG data.

Not implemented yet. It will apply the named montage (channel positions) and
re-reference the data to the requested reference. ``process()`` validates
its inputs and then raises ``NotImplementedError``; no synthetic result is
produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - MNE montages: https://mne.tools/stable/auto_tutorials/intro/40_sensor_locations.html
    - EEGLAB: https://eeglab.org/
"""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_health.types.health_signal_payload import HealthSignalPayload


class EEGMontageApplier(Knot):
    """Apply electrode montage (re-reference, set channel positions) to EEG data. Not implemented yet: raises ``NotImplementedError``."""

    _valid_references: ClassVar[frozenset[str]] = frozenset(
        {"average", "linked_mastoids", "cz", "nose"}
    )

    def __init__(
        self,
        *,
        signal: Knot | HealthSignalPayload,
        montage_name: Knot | str,
        reference: Knot | str,
        drop_channels: Knot | tuple[str, ...] = (),
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            signal=signal,
            montage_name=montage_name,
            reference=reference,
            drop_channels=drop_channels,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        signal: HealthSignalPayload,
        montage_name: str,
        reference: str,
        drop_channels: tuple[str, ...] = (),
        **_: Any,
    ) -> dict[str, Any]:
        """Apply montage and return channel positions for the EEG payload.

        Args:
            signal: The HealthSignalPayload whose channel count drives position lookup.
            montage_name: Non-empty string identifying the electrode layout
                (e.g. '10-20', '10-10', 'biosemi64').
            reference: Re-reference scheme; one of 'average', 'linked_mastoids', 'cz', 'nose'.
            drop_channels: Tuple of channel names to exclude (reduces n_channels).

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If signal is not HealthSignalPayload.
            ValueError: If montage_name is empty or reference is invalid.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(signal, HealthSignalPayload):
            raise TypeError("EEGMontageApplier: signal must be a HealthSignalPayload")
        if not isinstance(montage_name, str) or not montage_name:
            raise ValueError("EEGMontageApplier: montage_name must be a non-empty string")
        if reference not in self._valid_references:
            raise ValueError(
                "EEGMontageApplier: reference must be one of "
                "'average', 'linked_mastoids', 'cz', 'nose'"
            )
        raise NotImplementedError(
            "EEGMontageApplier: real implementation needs named montage lookup and re-referencing "
            "(for example MNE set_montage / set_eeg_reference); no synthetic result is produced"
        )
