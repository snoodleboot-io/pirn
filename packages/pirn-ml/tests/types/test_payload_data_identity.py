"""ML payloads hash by frame *and* data, stably across processes (PIR-884).

Every ML payload wraps its arrays in a ``PirnOpaqueValue`` dataclass whose audit
view is a summary (``MLFeatures`` reports a row count), so equal shapes used to
hash equal whatever the numbers. Run as a script, this module prints its sample
hashes as JSON; the cross-process test compares them with the hashes computed in
the test process.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any

import numpy as np
import pytest
from pirn.core.content_hasher import ContentHasher

from pirn_ml.types.data_split_payload import DataSplitPayload
from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.dataset_payload import DatasetPayload
from pirn_ml.types.eval_metadata import EvalMetadata
from pirn_ml.types.eval_metrics import EvalMetrics
from pirn_ml.types.eval_report_payload import EvalReportPayload
from pirn_ml.types.fitted_estimator import FittedEstimator
from pirn_ml.types.ml_features import MLFeatures
from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_arrays import SplitArrays
from pirn_ml.types.split_manifest import SplitManifest
from pirn_ml.types.trained_model_payload import TrainedModelPayload


class _Samples:
    """One payload per type, under a fixed frame, with data scaled by ``scale``."""

    stamp = datetime(2024, 1, 1, tzinfo=UTC)

    @staticmethod
    def manifest(name: str, rows: int) -> DatasetManifest:
        return DatasetManifest(name, ("a", "b"), "y", rows, "mem://d", _Samples.stamp)

    @staticmethod
    def build(scale: float) -> dict[str, Any]:
        from sklearn.linear_model import LinearRegression

        features = np.arange(6.0).reshape(3, 2)
        target = np.array([0.0, 1.0, 3.0])
        estimator = LinearRegression().fit(features * scale, target)
        return {
            "dataset": DatasetPayload(
                _Samples.manifest("d", 3), MLFeatures(features * scale, target)
            ),
            "data_split": DataSplitPayload(
                SplitManifest(
                    train=_Samples.manifest("train", 2), test=_Samples.manifest("test", 1)
                ),
                SplitArrays(features[:2] * scale, features[2:]),
            ),
            "eval_report": EvalReportPayload(
                EvalMetadata("m", "d", _Samples.stamp),
                EvalMetrics(scores=MappingProxyType({"r2": 0.5 * scale})),
            ),
            "trained_model": TrainedModelPayload(
                ModelManifest(
                    "m", "linear", {"fit_intercept": True}, ("a", "b"), "y", _Samples.stamp
                ),
                FittedEstimator(estimator, "linear"),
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


_names = ["data_split", "dataset", "eval_report", "trained_model"]


@pytest.fixture(autouse=True)
def _needs_sklearn() -> None:
    pytest.importorskip("sklearn")


@pytest.mark.parametrize("name", _names)
def test_equal_frame_different_data_hashes_differently(name: str) -> None:
    assert ContentHasher.hash(_Samples.build(1.0)[name]) != ContentHasher.hash(
        _Samples.build(2.0)[name]
    )


@pytest.mark.parametrize("name", _names)
def test_equal_frame_equal_data_hashes_equal(name: str) -> None:
    assert ContentHasher.hash(_Samples.build(1.0)[name]) == ContentHasher.hash(
        _Samples.build(1.0)[name]
    )


@pytest.mark.parametrize("seed", ["1", "4242"])
def test_hashes_are_stable_across_processes(seed: str) -> None:
    assert _hashes_in_a_fresh_process(seed) == _Samples.hashes()


if __name__ == "__main__":
    print(json.dumps(_Samples.hashes()))
