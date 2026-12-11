"""Dataframes hash by content, stably across processes (PIR-884).

A raw pandas, polars or Arrow frame used to have no canonical form at all, so
every one hashed to the same ``sha256:unhashable:<type>`` sentinel and the
engine's ``DataStore`` (keyed by that hash) kept only the last frame written. Run
as a script, this module prints its sample hashes as JSON; the cross-process
test compares them with the hashes computed in the test process.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any

import pandas as pd
import polars as pl
import pyarrow as pa
import pytest
from pirn.core.content_hasher import ContentHasher


class _Samples:
    """One frame per library, with one value shifted by ``shift``."""

    @staticmethod
    def build(shift: int) -> dict[str, Any]:
        columns = {"id": [1, 2, 3 + shift], "name": ["a", "b", None], "score": [0.5, 1.5, 2.5]}
        return {
            "pandas_frame": pd.DataFrame(columns),
            "pandas_series": pd.Series(columns["id"], name="id"),
            "polars_frame": pl.DataFrame(columns),
            "polars_series": pl.Series("id", columns["id"]),
            "arrow_table": pa.table(columns),
            "arrow_array": pa.array(columns["id"]),
        }

    @staticmethod
    def hashes() -> dict[str, str]:
        return {name: ContentHasher.hash(frame) for name, frame in _Samples.build(0).items()}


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


@pytest.mark.parametrize("name", sorted(_Samples.build(0)))
def test_different_values_hash_differently(name: str) -> None:
    assert ContentHasher.hash(_Samples.build(0)[name]) != ContentHasher.hash(
        _Samples.build(1)[name]
    )


@pytest.mark.parametrize("name", sorted(_Samples.build(0)))
def test_equal_values_hash_equal_and_never_to_the_sentinel(name: str) -> None:
    digest = ContentHasher.hash(_Samples.build(0)[name], strict=True)
    assert digest == ContentHasher.hash(_Samples.build(0)[name])


def test_polars_nulls_do_not_collide_with_values() -> None:
    assert ContentHasher.hash(pl.Series("x", [1, None])) != ContentHasher.hash(
        pl.Series("x", [1, 0])
    )


def test_column_names_are_part_of_the_identity() -> None:
    frame = pl.DataFrame({"a": [1, 2]})
    assert ContentHasher.hash(frame) != ContentHasher.hash(frame.rename({"a": "b"}))


@pytest.mark.parametrize("seed", ["1", "4242"])
def test_hashes_are_stable_across_processes(seed: str) -> None:
    assert _hashes_in_a_fresh_process(seed) == _Samples.hashes()


if __name__ == "__main__":
    print(json.dumps(_Samples.hashes()))
