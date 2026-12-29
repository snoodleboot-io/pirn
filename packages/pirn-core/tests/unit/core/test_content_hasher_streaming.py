"""ContentHasher streams canonical JSON into SHA-256, iteratively (PIR-904)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from typing import Any

import numpy as np
from pydantic import BaseModel

from pirn.core.content_hasher import ContentHasher
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry


class _Model(BaseModel):
    a: int
    b: list[str]


def _expected(value: object, *, by_content: bool = False) -> str:
    tree = ContentHasher._canonicalise(value, by_content=by_content)  # pyright: ignore[reportPrivateUsage]  # the tree is the reference form
    text = json.dumps(tree, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(text).hexdigest()


def _nested_list(depth: int) -> object:
    value: object = 0
    for _ in range(depth):
        value = [value]
    return value


def _nested_dict(depth: int) -> object:
    value: object = 0
    for _ in range(depth):
        value = {"k": value}
    return value


def test_streamed_digest_is_the_digest_of_the_canonical_json() -> None:
    values: list[object] = [
        None,
        True,
        -3,
        1 << 3000,
        1.5,
        float("nan"),
        float("-inf"),
        "xé\x00",
        [1, [2, (3,)]],
        {"b": 1, "a": [None, {"z": "q"}], 3: 4},
        {1, 2, 3},
        b"abc",
        np.arange(5),
        _Model(a=1, b=["x"]),
        {"m": _Model(a=2, b=[])},
    ]
    for value in values:
        assert ContentHasher.hash(value) == _expected(value)
        assert ContentHasher.content_digest(value) == _expected(value, by_content=True)


def test_an_unchanged_form_keeps_its_hash() -> None:
    # The version is recorded, not mixed in: forms version 2 did not change
    # hash exactly as before (stored row hashes and idempotency keys survive).
    assert ContentHasher.canonical_version == 2
    assert ContentHasher.hash(1) == "sha256:" + hashlib.sha256(b"1").hexdigest()
    assert ContentHasher.hash(b"raw") == "sha256:" + (
        hashlib.sha256(b'{"__bytes__":"726177"}').hexdigest()
    )


def test_large_bytes_are_digested_not_rendered_as_hex() -> None:
    data = b"\x00\x01" * 40_000
    form = ContentHasher._canonicalise(data)  # pyright: ignore[reportPrivateUsage]  # the canonical form is what is pinned
    assert form == {"__bytes__": {"length": 80_000, "sha256": hashlib.sha256(data).hexdigest()}}
    assert ContentHasher.hash(data) != ContentHasher.hash(data[:-1] + b"\x02")


async def test_a_run_records_the_canonical_version() -> None:
    @KnotFactory.knot
    async def one() -> int:
        return 1

    with Tapestry() as tapestry:
        one(_config=KnotConfig(id="one"))
    result = await tapestry.run(RunRequest())
    assert result.runtime_info["pirn_canonical_version"] == "2"


def test_values_nested_past_the_recursion_limit_hash() -> None:
    depth = max(2000, sys.getrecursionlimit() * 2)
    for make in (_nested_list, _nested_dict):
        deep = make(depth)
        digest = ContentHasher.hash(deep, strict=True)
        assert digest == ContentHasher.hash(make(depth))
        assert digest != ContentHasher.hash(make(depth - 1))
        assert ContentHasher.content_digest(deep).startswith("sha256:")


def test_a_run_returning_a_2000_deep_value_succeeds() -> None:
    @KnotFactory.knot
    async def deep() -> Any:
        return _nested_list(2000)

    with Tapestry() as tapestry:
        deep(_config=KnotConfig(id="deep"))
    result = asyncio.run(tapestry.run(RunRequest()))
    assert result.succeeded
    [row] = result.lineage
    assert row.output_hash == ContentHasher.hash(_nested_list(2000))


def test_a_cyclic_value_is_unhashable_rather_than_a_hang() -> None:
    looped: list[object] = [1]
    looped.append(looped)
    assert ContentHasher.hash(looped).startswith("sha256:unhashable:")
    # By content it falls back to the pickle, which follows references.
    assert ContentHasher.content_digest(looped).startswith("sha256:")


def test_a_shared_but_acyclic_value_is_not_mistaken_for_a_cycle() -> None:
    shared = [1, 2]
    assert ContentHasher.hash([shared, shared]) == ContentHasher.hash([[1, 2], [1, 2]])
