"""Per-knot value retention in the engine (PIR-885).

``KnotConfig.value_retention`` decides whether the engine puts a knot's output
into the ``DataStore``; a store's ``max_value_bytes`` can decline one.  Either
way the lineage row keeps the output hash and says whether the value was kept.
"""

from __future__ import annotations

from typing import Any

import pytest

from pirn.backends.in_memory.in_memory_data_store import InMemoryDataStore
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_lineage import KnotLineage
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.core.value_retention_mode import ValueRetentionMode
from pirn.engine.lineage_recorder import LineageRecorder
from pirn.engine.run_value_hashes import RunValueHashes
from pirn.engine.value_persistence import ValuePersistence
from pirn.tapestry import Tapestry


class Square(Knot):
    def __init__(self, x: Knot, **kwargs: Any) -> None:
        super().__init__(x=x, **kwargs)

    async def process(self, x: int, **_: Any) -> int:
        return x * x


class Text(Knot):
    def __init__(self, n: Knot, **kwargs: Any) -> None:
        super().__init__(n=n, **kwargs)

    async def process(self, n: int, **_: Any) -> str:
        return "z" * n


class _Opaque:
    """No canonical form, no pickle-free digest: hashes to an identity token."""

    __slots__ = ("lock",)

    def __init__(self) -> None:
        import threading

        self.lock = threading.Lock()


class MakesOpaque(Knot):
    def __init__(self, x: Knot, **kwargs: Any) -> None:
        super().__init__(x=x, **kwargs)

    async def process(self, x: int, **_: Any) -> Any:
        return _Opaque()


def _rows(lineage: list[KnotLineage]) -> dict[str, KnotLineage]:
    return {row.knot_id: row for row in lineage}


async def test_store_is_the_default_and_keeps_the_value() -> None:
    # Arrange
    with Tapestry() as tapestry:
        Square(x=Parameter(name="x", type_=int), _config=KnotConfig(id="sq"))

    # Act
    result = await tapestry.run(RunRequest(parameters={"x": 7}))

    # Assert
    row = _rows(result.lineage)["sq"]
    assert row.value_stored is True
    assert "value_not_stored" not in row.extra
    assert row.output_hash is not None
    assert await tapestry.data_store.get(row.output_hash) == 49


async def test_recompute_skips_the_store_but_records_the_hash_and_marker() -> None:
    # Arrange
    config = KnotConfig(id="sq", value_retention=ValueRetentionMode.RECOMPUTE)
    with Tapestry() as tapestry:
        Square(x=Parameter(name="x", type_=int), _config=config)

    # Act
    result = await tapestry.run(RunRequest(parameters={"x": 7}))

    # Assert
    row = _rows(result.lineage)["sq"]
    assert result.outputs["sq"] == 49
    assert row.output_hash == RunValueHashes().hash(49)
    assert row.value_stored is False
    assert row.extra["value_not_stored"] == "recompute"
    assert not await tapestry.data_store.has(row.output_hash)
    # The parameter is still STORE, untouched by its child's setting.
    assert _rows(result.lineage)["param:x"].value_stored is True


async def test_a_child_of_a_recompute_knot_still_receives_its_value() -> None:
    # Arrange
    with Tapestry() as tapestry:
        sq = Square(
            x=Parameter(name="x", type_=int),
            _config=KnotConfig(id="sq", value_retention=ValueRetentionMode.RECOMPUTE),
        )
        Square(x=sq, _config=KnotConfig(id="sq2"))

    # Act
    result = await tapestry.run(RunRequest(parameters={"x": 3}))

    # Assert
    assert result.outputs["sq2"] == 81


async def test_a_store_size_limit_downgrades_an_oversize_value() -> None:
    # Arrange
    store = InMemoryDataStore(max_value_bytes=500)
    with Tapestry(data_store=store) as tapestry:
        n = Parameter(name="n", type_=int)
        Text(n=n, _config=KnotConfig(id="text"))

    # Act
    small = await tapestry.run(RunRequest(parameters={"n": 10}))
    big = await tapestry.run(RunRequest(parameters={"n": 10_000}))

    # Assert
    small_row = _rows(small.lineage)["text"]
    big_row = _rows(big.lineage)["text"]
    assert small_row.value_stored is True
    assert big_row.value_stored is False
    assert big_row.extra["value_not_stored"] == "store_declined"
    assert big_row.output_hash is not None
    assert not await store.has(big_row.output_hash)
    assert big.outputs["text"] == "z" * 10_000


async def test_a_value_with_only_an_identity_hash_is_stored_even_under_recompute() -> None:
    # Arrange — such a value could never be verified on recompute.
    config = KnotConfig(id="opaque", value_retention=ValueRetentionMode.RECOMPUTE)
    with Tapestry() as tapestry:
        MakesOpaque(x=Parameter(name="x", type_=int), _config=config)

    # Act
    result = await tapestry.run(RunRequest(parameters={"x": 1}))

    # Assert
    row = _rows(result.lineage)["opaque"]
    assert row.output_hash is not None
    assert not RunValueHashes.is_reproducible(row.output_hash)
    assert row.value_stored is True
    assert await tapestry.data_store.has(row.output_hash)


async def test_persist_reports_what_the_store_did() -> None:
    # Arrange
    store = InMemoryDataStore(max_value_bytes=100)
    keep = Square(x=Parameter(name="x", type_=int), _config=KnotConfig(id="keep"))

    # Act
    small = await ValuePersistence.persist(keep, "sha256:small", "a", store)
    large = await ValuePersistence.persist(keep, "sha256:large", "a" * 1_000, store)

    # Assert
    assert (small, large) == (True, False)
    assert await store.has("sha256:small")
    assert not await store.has("sha256:large")


@pytest.mark.parametrize("mode", list(ValueRetentionMode))
def test_retention_does_not_change_the_knot_config_hash(mode: ValueRetentionMode) -> None:
    # Arrange
    baseline = Square(x=Parameter(name="x", type_=int), _config=KnotConfig(id="sq"))
    configured = Square(
        x=Parameter(name="x", type_=int), _config=KnotConfig(id="sq", value_retention=mode)
    )

    # Act / Assert — retention is not identity; recordings stay replayable.
    assert LineageRecorder.config_hash(configured) == LineageRecorder.config_hash(baseline)
    assert "value_retention" not in configured.config.model_dump(mode="json")


def test_an_unknown_retention_mode_is_refused() -> None:
    with pytest.raises(ValueError, match="value_retention"):
        KnotConfig(id="sq", value_retention="sometimes")
