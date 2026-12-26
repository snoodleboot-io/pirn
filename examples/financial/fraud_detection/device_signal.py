"""``DeviceSignal`` — device fingerprint outcome."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class DeviceSignal:
    """Device fingerprint match against known fraud devices."""

    known_fraud_device: bool
    device_age_days: int
