"""Signal payloads hash by frame *and* data, stably across processes (PIR-884).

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

from pirn_signal.types.feature_frame import FeatureFrame
from pirn_signal.types.feature_payload import FeaturePayload
from pirn_signal.types.signal_frame import SignalFrame
from pirn_signal.types.signal_payload import SignalPayload
from pirn_signal.types.source_frame import SourceFrame
from pirn_signal.types.source_payload import SourcePayload
from pirn_signal.types.spectrum_frame import SpectrumFrame
from pirn_signal.types.spectrum_payload import SpectrumPayload
from pirn_signal.types.wavelet_frame import WaveletFrame
from pirn_signal.types.wavelet_payload import WaveletPayload


class _Samples:
    """One payload per type, under a fixed frame, with data scaled by ``scale``."""

    stamp = datetime(2024, 1, 1, tzinfo=UTC)

    @staticmethod
    def build(scale: float) -> dict[str, Any]:
        return {
            "signal": SignalPayload(
                SignalFrame("s1", 2, 100.0, 50, _Samples.stamp),
                np.arange(100.0).reshape(2, 50) * scale,
            ),
            "source": SourcePayload(
                SourceFrame("s1", 2, (2, 2)), np.arange(8.0).reshape(2, 4) * scale
            ),
            "spectrum": SpectrumPayload(
                SpectrumFrame("s1", 4, 1.0), np.array([1.0, 2, 3, 4]) * scale
            ),
            "feature": FeaturePayload(
                FeatureFrame("s1", 1, ("rms", "peak")), np.array([[0.5, 1.0]]) * scale
            ),
            "wavelet": WaveletPayload(
                WaveletFrame("s1", "db4", 2), [np.arange(4.0) * scale, np.arange(2.0) * scale]
            ),
        }

    @staticmethod
    def hashes() -> dict[str, str]:
        return {name: ContentHasher.hash(payload) for name, payload in _Samples.build(1.0).items()}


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


@pytest.mark.parametrize("name", sorted(_Samples.build(1.0)))
def test_equal_frame_different_data_hashes_differently(name: str) -> None:
    assert ContentHasher.hash(_Samples.build(1.0)[name]) != ContentHasher.hash(
        _Samples.build(2.0)[name]
    )


@pytest.mark.parametrize("name", sorted(_Samples.build(1.0)))
def test_equal_frame_equal_data_hashes_equal(name: str) -> None:
    assert ContentHasher.hash(_Samples.build(1.0)[name]) == ContentHasher.hash(
        _Samples.build(1.0)[name]
    )


@pytest.mark.parametrize("seed", ["1", "4242"])
def test_hashes_are_stable_across_processes(seed: str) -> None:
    assert _hashes_in_a_fresh_process(seed) == _Samples.hashes()


if __name__ == "__main__":
    print(json.dumps(_Samples.hashes()))
