"""Benchmark: storage and run/replay time under each value-retention policy (PIR-885).

Ten knots each build a 50 MiB float64 array (6 553 600 elements) from a seed; a
terminal reduces them to one float.  The same pipeline runs against a signed
``LocalDiskDataStore`` three ways:

* ``store`` — every array written (the pre-PIR-885 behaviour);
* ``recompute`` — the ten array knots set to ``ValueRetentionMode.RECOMPUTE``;
* ``threshold`` — every knot ``STORE``, the store capped at 8 MiB per value, so
  the arrays are declined and the small values kept.

Each scenario reports the bytes on disk after the run, the live run's wall time
and a full replay's wall time (replay serves stored values and recomputes the
rest, verifying each against its recorded hash).  A fourth row times the
pickle-era encoding of one array against the native ``.npy`` one.

Run with::

    pytest tests/perf/test_bench_value_retention.py -s -p no:cacheprovider
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from pirn.backends.base.value_codec import ValueCodec
from pirn.backends.local_disk_data_store import LocalDiskDataStore
from pirn.backends.signer import Signer
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.core.value_retention_mode import ValueRetentionMode
from pirn.recording.replay_session import ReplaySession
from pirn.tapestry import Tapestry

pytestmark = pytest.mark.slow

_elements = 50 * 1024 * 1024 // 8  # 50 MiB of float64
_arrays = 10


class MakeArray(Knot):
    """A deterministic 50 MiB array: cheap to rebuild from its seed."""

    def __init__(self, seed: Knot, index: int, **kwargs: Any) -> None:
        super().__init__(seed=seed, index=index, **kwargs)

    async def process(self, seed: int, index: int, **_: Any) -> Any:
        return np.random.default_rng(seed * 1_000 + index).random(_elements)


class Reduce(Knot):
    def __init__(self, **parents: Knot) -> None:
        super().__init__(**parents)

    async def process(self, **arrays: Any) -> float:
        return float(sum(float(array.mean()) for array in arrays.values()))


def _build(store: LocalDiskDataStore, mode: ValueRetentionMode) -> Tapestry:
    with Tapestry(data_store=store) as tapestry:
        seed = Parameter(name="seed", type_=int)
        parents = {
            f"a{i}": MakeArray(
                seed=seed,
                index=i,
                _config=KnotConfig(id=f"array{i}", value_retention=mode),
            )
            for i in range(_arrays)
        }
        Reduce(**parents, _config=KnotConfig(id="total"))
    return tapestry


def _disk_bytes(root: Path) -> int:
    return sum(path.stat().st_size for path in root.rglob("*") if path.is_file())


async def _scenario(root: Path, mode: ValueRetentionMode, limit: int | None) -> dict[str, Any]:
    store = LocalDiskDataStore(root, signer=Signer.test_signer(), max_value_bytes=limit)
    tapestry = _build(store, mode)
    started = time.perf_counter()
    original = await tapestry.run(RunRequest(parameters={"seed": 7}))
    run_s = time.perf_counter() - started
    stored = _disk_bytes(root)
    session = await ReplaySession.from_history(history=tapestry.history, run_id=original.run_id)
    started = time.perf_counter()
    replayed = await tapestry.run(RunRequest(parameters={"seed": 7}), replay=session)
    replay_s = time.perf_counter() - started
    assert replayed.outputs["total"] == original.outputs["total"]
    kept = sum(1 for row in original.lineage if row.value_stored)
    return {"stored_bytes": stored, "run_s": run_s, "replay_s": replay_s, "kept": kept}


async def test_bench_value_retention(tmp_path: Path) -> None:
    # Arrange / Act
    results = {
        "store": await _scenario(tmp_path / "store", ValueRetentionMode.STORE, None),
        "recompute": await _scenario(tmp_path / "recompute", ValueRetentionMode.RECOMPUTE, None),
        "threshold": await _scenario(
            tmp_path / "threshold", ValueRetentionMode.STORE, 8 * 1024 * 1024
        ),
    }
    array = np.random.default_rng(0).random(_elements)
    import cloudpickle

    started = time.perf_counter()
    pickled = cloudpickle.dumps(array)
    pickle_s = time.perf_counter() - started
    started = time.perf_counter()
    native = ValueCodec().encode(array)
    native_s = time.perf_counter() - started
    started = time.perf_counter()
    ValueCodec().decode(native)
    decode_s = time.perf_counter() - started

    # Report
    print()
    print(f"{_arrays} x {_elements * 8 / 2**20:.0f} MiB float64 arrays, signed LocalDiskDataStore")
    print(f"{'scenario':<10} {'stored MiB':>11} {'values kept':>12} {'run s':>7} {'replay s':>9}")
    for name, row in results.items():
        print(
            f"{name:<10} {row['stored_bytes'] / 2**20:>11.1f} {row['kept']:>12} "
            f"{row['run_s']:>7.2f} {row['replay_s']:>9.2f}"
        )
    print(
        f"one array: cloudpickle {len(pickled) / 2**20:.1f} MiB in {pickle_s:.3f}s; "
        f".npy {len(native) / 2**20:.1f} MiB in {native_s:.3f}s, decoded in {decode_s:.3f}s"
    )

    # Assert — the arrays dominate storage, and only STORE keeps them.
    assert results["store"]["stored_bytes"] > _arrays * _elements * 8
    assert results["recompute"]["stored_bytes"] < 1024 * 1024
    assert results["threshold"]["stored_bytes"] < 1024 * 1024
