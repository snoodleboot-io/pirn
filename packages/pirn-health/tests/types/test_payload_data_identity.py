"""Health payloads hash by frame *and* data, stably across processes (PIR-884).

Every payload here carries the same frame in both variants and differs only in
its data, which is exactly what used to hash equal. Run as a script, this module
prints its sample hashes as JSON; the cross-process test compares them with the
hashes computed in the test process.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pytest
from pirn.core.content_hasher import ContentHasher

from pirn_health.types.dicom_payload import DICOMPayload
from pirn_health.types.dicom_series import DICOMSeries
from pirn_health.types.health_signal_frame import HealthSignalFrame
from pirn_health.types.health_signal_payload import HealthSignalPayload
from pirn_health.types.wsi_tile import WSITile
from pirn_health.types.wsi_tile_payload import WSITilePayload


class _Samples:
    """One payload per type, under a fixed frame, with data scaled by ``scale``."""

    stamp = datetime(2024, 1, 1, tzinfo=UTC)

    @staticmethod
    def build(scale: int) -> dict[str, Any]:
        return {
            "dicom": DICOMPayload(
                DICOMSeries("1.2", "1.2.3", "CT", 2, _Samples.stamp),
                np.arange(8, dtype=np.int16).reshape(2, 2, 2) * scale,
            ),
            "health_signal": HealthSignalPayload(
                HealthSignalFrame("ecg", 1, 250.0, 4, _Samples.stamp),
                np.array([[0.1, 0.2, 0.3, 0.4]]) * scale,
            ),
            "wsi_tile": WSITilePayload(
                WSITile("slide", 0, 0, 0, 2, 2),
                np.arange(12, dtype=np.uint8).reshape(2, 2, 3) * np.uint8(scale),
            ),
        }

    @staticmethod
    def hashes() -> dict[str, str]:
        return {name: ContentHasher.hash(payload) for name, payload in _Samples.build(1).items()}


def _hashes_in_a_fresh_process(seed: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COV_CORE_", "COVERAGE_"))}
    env["PYTHONPATH"] = os.pathsep.join(entry for entry in sys.path if entry)
    env["PYTHONHASHSEED"] = seed  # str hashing differs per seed
    completed = subprocess.run(
        [sys.executable, "-P", __file__],
        capture_output=True,
        text=True,
        env=env,
        timeout=50,
        check=True,
    )
    return json.loads(completed.stdout)


@pytest.mark.parametrize("name", sorted(_Samples.build(1)))
def test_equal_frame_different_data_hashes_differently(name: str) -> None:
    assert ContentHasher.hash(_Samples.build(1)[name]) != ContentHasher.hash(
        _Samples.build(2)[name]
    )


@pytest.mark.parametrize("name", sorted(_Samples.build(1)))
def test_equal_frame_equal_data_hashes_equal(name: str) -> None:
    assert ContentHasher.hash(_Samples.build(1)[name]) == ContentHasher.hash(
        _Samples.build(1)[name]
    )


@pytest.mark.parametrize("seed", ["1", "4242"])
def test_hashes_are_stable_across_processes(seed: str) -> None:
    assert _hashes_in_a_fresh_process(seed) == _Samples.hashes()


if __name__ == "__main__":
    print(json.dumps(_Samples.hashes()))
