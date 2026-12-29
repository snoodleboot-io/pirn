"""Tests for :class:`KeyedLineageStore` (ADR "agents speaks core" WS3 part 4).

A keyed identity is a knot id, not a KV slot: these exercise real writes
(each its own single-knot ``Tapestry.run()``) and reads
(``RunHistory.query_latest_lineage_by_knot_id`` + ``DataStore.get``) rather
than mocking the engine.
"""

from __future__ import annotations

import pytest
from pirn.backends.in_memory.in_memory_data_store import InMemoryDataStore
from pirn.backends.in_memory.in_memory_history import InMemoryHistory
from pirn.core.content_hasher import ContentHasher
from pirn.core.identity.identity_resolver import IdentityResolver
from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.core.run_result import RunResult
from pirn.exceptions.value_evicted_error import ValueEvictedError
from pirn.tapestry import Tapestry

from pirn_agents.memory.stores.keyed_lineage_store import KeyedLineageStore
from tests.memory.keyed_put_knot import KeyedPutKnot
from tests.memory.tapestry_reference_keyed_write import TapestryReferenceKeyedWrite


@pytest.fixture
def store() -> KeyedLineageStore:
    return KeyedLineageStore(history=InMemoryHistory(), data_store=InMemoryDataStore())


class TestIdentity:
    def test_joins_namespace_and_key(self) -> None:
        assert KeyedLineageStore.identity("ns", "k1") == "ns:k1"

    def test_rejects_empty_namespace(self) -> None:
        with pytest.raises(ValueError):
            KeyedLineageStore.identity("", "k1")

    def test_rejects_empty_key(self) -> None:
        with pytest.raises(ValueError):
            KeyedLineageStore.identity("ns", "")

    @pytest.mark.parametrize(
        "key",
        ["../../etc/passwd", "a/b/c", "with space", "unicode-ключ", "?*<>|"],
        ids=["traversal", "slashes", "space", "unicode", "wildcards"],
    )
    def test_escapes_filesystem_hostile_keys_into_a_valid_knot_id(self, key: str) -> None:
        identity = KeyedLineageStore.identity("ns", key)
        KnotConfig(id=identity)  # must not raise

    def test_a_colon_inside_a_component_cannot_be_mistaken_for_the_separator(self) -> None:
        # Without escaping the colon *inside* a component, ("a", "b:c") and
        # ("a:b", "c") would collide on the same literal string "a:b:c".
        assert KeyedLineageStore.identity("a", "b:c") != KeyedLineageStore.identity("a:b", "c")

    def test_a_literal_dot_does_not_collide_with_an_escape_sequence(self) -> None:
        # "." is the escape leader, so a caller's own "." must itself be
        # escaped -- otherwise key="." and key="2e" (an already-hex-looking
        # string) could produce indistinguishable output.
        assert KeyedLineageStore.identity("ns", ".") != KeyedLineageStore.identity("ns", "2e")


class TestPutAndGet:
    async def test_get_missing_key_returns_none(self, store: KeyedLineageStore) -> None:
        assert await store.get(namespace="ns", key="absent") is None

    async def test_put_then_get_round_trips(self, store: KeyedLineageStore) -> None:
        await store.put(namespace="ns", key="k1", value={"v": 1})
        assert await store.get(namespace="ns", key="k1") == {"v": 1}

    async def test_put_returns_the_knot_id(self, store: KeyedLineageStore) -> None:
        identity = await store.put(namespace="ns", key="k1", value={"v": 1})
        assert identity == "ns:k1"

    async def test_second_put_overwrites_what_get_returns(self, store: KeyedLineageStore) -> None:
        await store.put(namespace="ns", key="k1", value={"v": 1})
        await store.put(namespace="ns", key="k1", value={"v": 2})
        assert await store.get(namespace="ns", key="k1") == {"v": 2}

    async def test_different_keys_do_not_collide(self, store: KeyedLineageStore) -> None:
        await store.put(namespace="ns", key="a", value={"v": "a"})
        await store.put(namespace="ns", key="b", value={"v": "b"})
        assert await store.get(namespace="ns", key="a") == {"v": "a"}
        assert await store.get(namespace="ns", key="b") == {"v": "b"}

    async def test_different_namespaces_do_not_collide(self, store: KeyedLineageStore) -> None:
        await store.put(namespace="ns1", key="k", value={"v": 1})
        await store.put(namespace="ns2", key="k", value={"v": 2})
        assert await store.get(namespace="ns1", key="k") == {"v": 1}
        assert await store.get(namespace="ns2", key="k") == {"v": 2}

    async def test_every_write_is_its_own_lineage_row(self, store: KeyedLineageStore) -> None:
        await store.put(namespace="ns", key="k1", value={"v": 1})
        await store.put(namespace="ns", key="k1", value={"v": 2})
        rows = await store.history.query_lineage_by_knot_id("ns:k1")
        assert len(rows) == 2


class TestLatestOutputHash:
    async def test_none_when_never_written(self, store: KeyedLineageStore) -> None:
        assert await store.latest_output_hash(namespace="ns", key="absent") is None

    async def test_matches_content_hash_of_the_written_value(
        self, store: KeyedLineageStore
    ) -> None:
        value = {"v": 1}
        await store.put(namespace="ns", key="k1", value=value)
        assert await store.latest_output_hash(namespace="ns", key="k1") == ContentHasher.hash(value)

    async def test_changes_when_the_value_changes(self, store: KeyedLineageStore) -> None:
        await store.put(namespace="ns", key="k1", value={"v": 1})
        first = await store.latest_output_hash(namespace="ns", key="k1")
        await store.put(namespace="ns", key="k1", value={"v": 2})
        second = await store.latest_output_hash(namespace="ns", key="k1")
        assert first != second

    async def test_unchanged_when_the_same_value_is_written_again(
        self, store: KeyedLineageStore
    ) -> None:
        await store.put(namespace="ns", key="k1", value={"v": 1})
        first = await store.latest_output_hash(namespace="ns", key="k1")
        await store.put(namespace="ns", key="k1", value={"v": 1})
        second = await store.latest_output_hash(namespace="ns", key="k1")
        assert first == second


class TestDelete:
    async def test_delete_makes_get_return_none(self, store: KeyedLineageStore) -> None:
        await store.put(namespace="ns", key="k1", value={"v": 1})
        await store.delete(namespace="ns", key="k1")
        assert await store.get(namespace="ns", key="k1") is None

    async def test_delete_of_an_absent_key_is_a_harmless_no_op_write(
        self, store: KeyedLineageStore
    ) -> None:
        await store.delete(namespace="ns", key="never-written")
        assert await store.get(namespace="ns", key="never-written") is None

    async def test_rewriting_after_delete_makes_it_visible_again(
        self, store: KeyedLineageStore
    ) -> None:
        await store.put(namespace="ns", key="k1", value={"v": 1})
        await store.delete(namespace="ns", key="k1")
        await store.put(namespace="ns", key="k1", value={"v": 2})
        assert await store.get(namespace="ns", key="k1") == {"v": 2}

    async def test_history_keeps_every_write_including_the_tombstone(
        self, store: KeyedLineageStore
    ) -> None:
        await store.put(namespace="ns", key="k1", value={"v": 1})
        await store.delete(namespace="ns", key="k1")
        rows = await store.history.query_lineage_by_knot_id("ns:k1")
        assert len(rows) == 2


class TestConstruction:
    def test_rejects_non_run_history(self) -> None:
        with pytest.raises(TypeError):
            KeyedLineageStore(history="bad", data_store=InMemoryDataStore())  # pyright: ignore[reportArgumentType]  # string instead of history store: constructor must reject

    def test_rejects_non_data_store(self) -> None:
        with pytest.raises(TypeError):
            KeyedLineageStore(history=InMemoryHistory(), data_store="bad")  # pyright: ignore[reportArgumentType]  # string instead of data store: constructor must reject


class _LosingDataStore(InMemoryDataStore):
    """A value plane that accepts a write and then cannot produce it again."""

    async def get(self, content_hash: str) -> object:
        raise ValueEvictedError(
            content_hash=content_hash, ceiling="1 values", store_name="_LosingDataStore"
        )


class TestALostValueIsNotReportedAsAbsence:
    """PIR-873: ``except KeyError: return None`` made data loss look like absence."""

    async def test_an_evicted_value_raises_instead_of_reading_as_absent(self) -> None:
        # Arrange — the row records a successful write; the value plane lost it.
        losing = KeyedLineageStore(history=InMemoryHistory(), data_store=_LosingDataStore())
        await losing.put(namespace="ns", key="k1", value={"a": 1})

        # Act / Assert
        with pytest.raises(ValueEvictedError):
            await losing.get(namespace="ns", key="k1")

    async def test_a_never_written_key_is_still_absent(self, store: KeyedLineageStore) -> None:
        assert await store.get(namespace="ns", key="missing") is None

    async def test_a_deleted_key_is_still_absent(self, store: KeyedLineageStore) -> None:
        await store.put(namespace="ns", key="k1", value={"a": 1})
        await store.delete(namespace="ns", key="k1")
        assert await store.get(namespace="ns", key="k1") is None


class TestWriteIsADirectAppend:
    """PIR-904: a write records the row a one-knot run did, without running an engine."""

    async def test_row_matches_the_one_knot_tapestry_row(self) -> None:
        # Arrange
        direct = KeyedLineageStore(history=InMemoryHistory(), data_store=InMemoryDataStore())
        reference_history = InMemoryHistory()
        reference_data = InMemoryDataStore()
        value = {"v": 1, "text": "hello"}

        # Act
        await direct.put(namespace="ns", key="k1", value=value)
        await TapestryReferenceKeyedWrite.put(reference_history, reference_data, "ns:k1", value)

        # Assert -- identical but for run identity, timing, dispatcher and source snapshot
        mine = (await direct.history.query_lineage_by_knot_id("ns:k1"))[0]
        theirs = (await reference_history.query_lineage_by_knot_id("ns:k1"))[0]
        skip = {"run_id", "started_at", "finished_at", "dispatcher", "source_hash"}
        assert mine.model_dump(exclude=skip) == theirs.model_dump(exclude=skip)
        assert await direct.data_store.get(mine.output_hash or "") == value

    async def test_the_run_is_recorded_and_retrievable(self, store: KeyedLineageStore) -> None:
        await store.put(namespace="ns", key="k1", value={"v": 1})
        row = (await store.history.query_lineage_by_knot_id("ns:k1"))[0]
        run = await store.history.get_run(row.run_id)
        assert run is not None
        assert run.terminals_requested == ["ns:k1"]
        # History keeps the output hash; the value reads through the store.
        assert run.outputs.output_hashes == {"ns:k1": row.output_hash}
        assert run.reading_values_from(store.data_store).outputs == {"ns:k1": {"v": 1}}

    async def test_a_write_does_not_build_a_tapestry(
        self, store: KeyedLineageStore, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def forbidden(*_: object, **__: object) -> None:
            raise AssertionError("put must not construct a Tapestry")

        monkeypatch.setattr(Tapestry, "__init__", forbidden)
        await store.put(namespace="ns", key="k1", value={"v": 1})
        assert await store.get(namespace="ns", key="k1") == {"v": 1}


class _NamedActor(IdentityResolver):
    def resolve(self) -> str | None:
        return "ambient-actor"


class TestWriteKeepsLineageLinks:
    """PIR-904: the direct append links to the run it was made in.

    The old one-knot run recorded that link only in ``run_path``; its
    ``parent_run_id`` stayed ``None`` because only container knots pass it. The
    direct append records both, so ``RunHistory.children_of`` finds the write.
    """

    @staticmethod
    def _store() -> KeyedLineageStore:
        return KeyedLineageStore(history=InMemoryHistory(), data_store=InMemoryDataStore())

    @staticmethod
    async def _recorded_run(store: KeyedLineageStore) -> RunResult:
        row = (await store.history.query_lineage_by_knot_id("ns:k"))[0]
        run = await store.history.get_run(row.run_id)
        assert run is not None
        return run

    @pytest.mark.parametrize("resolver", [None, _NamedActor()], ids=["default", "inherited"])
    async def test_a_put_inside_a_run_links_to_it(self, resolver: IdentityResolver | None) -> None:
        direct, reference = self._store(), self._store()
        with Tapestry(identity_resolver=resolver) as tapestry:
            KeyedPutKnot(direct=direct, reference=reference, _config=KnotConfig(id="writer"))
            outer = await tapestry.run(RunRequest())
        assert outer.succeeded, outer.exceptions

        mine = await self._recorded_run(direct)
        theirs = await self._recorded_run(reference)
        assert mine.parent_run_id == outer.run_id
        assert theirs.parent_run_id is None  # the old path's gap
        assert mine.parent_knot_id == theirs.parent_knot_id
        assert mine.run_path == f"/{outer.run_id}/{mine.run_id}"
        assert theirs.run_path == f"/{outer.run_id}/{theirs.run_id}"
        assert mine.actor == theirs.actor
        if resolver is not None:
            assert mine.actor == "ambient-actor"
        children = await direct.history.children_of(outer.run_id)
        assert [child.run_id for child in children] == [mine.run_id]

    async def test_a_put_outside_any_run_matches_the_old_actor_and_parent(self) -> None:
        direct, reference = self._store(), self._store()
        await direct.put(namespace="ns", key="k", value={"v": 1})
        await TapestryReferenceKeyedWrite.put(
            reference.history, reference.data_store, "ns:k", {"v": 1}
        )

        mine = await self._recorded_run(direct)
        theirs = await self._recorded_run(reference)
        assert mine.actor is not None
        assert mine.actor == theirs.actor
        assert mine.parent_run_id is None and theirs.parent_run_id is None
        assert mine.parent_knot_id is None and theirs.parent_knot_id is None
        assert mine.run_path == f"/{mine.run_id}"
