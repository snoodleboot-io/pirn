"""Oil & gas payloads hash by frame *and* data, stably across processes (PIR-884).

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

from pirn_oilgas.types.deviation_survey import DeviationSurvey
from pirn_oilgas.types.deviation_survey_payload import DeviationSurveyPayload
from pirn_oilgas.types.las_file import LASFile
from pirn_oilgas.types.las_payload import LASPayload
from pirn_oilgas.types.mud_log import MudLog
from pirn_oilgas.types.mud_log_payload import MudLogPayload
from pirn_oilgas.types.scada_payload import ScadaPayload
from pirn_oilgas.types.scada_time_series import ScadaTimeSeries
from pirn_oilgas.types.segy_payload import SegyPayload
from pirn_oilgas.types.segy_volume import SegyVolume
from pirn_oilgas.types.well_path_3d import WellPath3D
from pirn_oilgas.types.well_path_3d_payload import WellPath3DPayload


class _Samples:
    """One payload per type, under a fixed frame, with data scaled by ``scale``."""

    stamp = datetime(2024, 1, 1, tzinfo=UTC)

    @staticmethod
    def build(scale: float) -> dict[str, Any]:
        stamp = _Samples.stamp
        return {
            "deviation_survey": DeviationSurveyPayload(
                DeviationSurvey("w1", 2, stamp), np.array([[0.0, 0, 0], [100.0, 1, 45]]) * scale
            ),
            "las": LASPayload(
                LASFile("w1", ("DEPT", "GR"), "m", stamp),
                {"DEPT": np.arange(3.0), "GR": np.array([50.0, 60, 70]) * scale},
            ),
            "mud_log": MudLogPayload(
                MudLog("w1", ("depth", "lith"), 2, "ft", stamp),
                ({"depth": 100.0 * scale, "lith": "sand"}, {"depth": 110.0, "lith": "shale"}),
            ),
            "scada": ScadaPayload(
                ScadaTimeSeries("p1", 3, 60.0, stamp), np.array([1.0, 2, 3]) * scale
            ),
            "segy": SegyPayload(
                SegyVolume("v1", 1, 2, 3, stamp),
                np.arange(6, dtype=np.float32).reshape(1, 2, 3) * np.float32(scale),
            ),
            "well_path_3d": WellPath3DPayload(
                WellPath3D("w1", 2, stamp), np.array([[0.0, 0, 0], [1, 1, 1]]) * scale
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
