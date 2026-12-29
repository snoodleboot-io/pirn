"""Protocol-conformance tests for backends.

Each backend that runs in-process (no server required) is tested against
the same scenarios.  Server-backed backends (Postgres, ValKey, real S3)
are gated by ``@pytest.mark.needs_*`` markers and skip by default.

The conformance contract:

* ``TapestryStore``: register / get / all / snapshot, with the
  duplicate-id-with-different-instance error case.
* ``RunHistory``: record_run / get_run / lineage queries by output
  hash, input hash, and knot id.
* ``DataStore``: put / get / has / scrub, with KeyError on missing
  get.

All three protocols also run the **same end-to-end pipeline** and
verify that lineage reconstructs across backends — i.e., the same run
produces the same output hashes regardless of which backend stored
them.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from pirn.backends.base.data_store import DataStore
from pirn.backends.base.run_history import RunHistory
from pirn.backends.base.tapestry_store import TapestryStore
from pirn.backends.in_memory.in_memory_data_store import InMemoryDataStore
from pirn.backends.in_memory.in_memory_history import InMemoryHistory
from pirn.backends.in_memory.in_memory_store import InMemoryStore
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry
from tests.integration.audit_view_scenario import AuditViewScenario

# --------------------------------------------------- backend factories
#
# Each factory returns a freshly-built backend.  Parametrization over
# these factories runs the same conformance scenario against every
# backend.


def _in_memory_store() -> TapestryStore:
    return InMemoryStore()


def _in_memory_history() -> RunHistory:
    return InMemoryHistory()


def _in_memory_data_store() -> DataStore:
    return InMemoryDataStore()


def _sqlite_store() -> TapestryStore:
    from pirn.backends.sqlite.sqlite_store import SQLiteStore

    return SQLiteStore(path=":memory:")


def _sqlite_history() -> RunHistory:
    from pirn.backends.sqlite.sqlite_history import SQLiteHistory

    return SQLiteHistory(path=":memory:")


def _duckdb_history() -> RunHistory:
    pytest.importorskip("duckdb")
    from pirn.backends.duckdb_history import DuckDBHistory

    return DuckDBHistory(path=":memory:")


def _disk_data_store(tmp_path: Path) -> DataStore:
    from pirn.backends.local_disk_data_store import LocalDiskDataStore

    return LocalDiskDataStore(tmp_path, allow_unsigned=True)


# --------------------------------------------------- TapestryStore tests


@pytest.fixture(params=[_in_memory_store, _sqlite_store])
def store(request) -> TapestryStore:
    return request.param()


@KnotFactory.knot
async def _f(x: int) -> int:
    return x


def test_store_register_and_get(store):
    p = Parameter("x", int, _config=KnotConfig(id="px"))
    # We're not using a Tapestry context here — register manually so the
    # test exercises the store's API directly.
    store.register(p)
    assert store.get("px") is p
    assert store.get("nope") is None


def test_store_all_returns_registered(store):
    p = Parameter("x", int, _config=KnotConfig(id="px"))
    q = Parameter("y", int, _config=KnotConfig(id="py"))
    store.register(p)
    store.register(q)
    ids = sorted(k.knot_id for k in store.all())
    assert ids == ["px", "py"]


def test_store_snapshot_lists_ids(store):
    p = Parameter("x", int, _config=KnotConfig(id="px"))
    store.register(p)
    snap = store.snapshot()
    assert "px" in snap.knot_ids


def test_store_idempotent_same_instance(store):
    p = Parameter("x", int, _config=KnotConfig(id="px"))
    store.register(p)
    store.register(p)  # should not raise
    assert len(store.all()) == 1


def test_store_rejects_duplicate_id_different_instance(store):
    p1 = Parameter("x", int, _config=KnotConfig(id="dup"))
    store.register(p1)
    p2 = Parameter("y", int, _config=KnotConfig(id="dup"))
    with pytest.raises(ValueError, match="already registered"):
        store.register(p2)


# --------------------------------------------------- RunHistory tests


@pytest.fixture(params=[_in_memory_history, _sqlite_history, _duckdb_history])
def history(request) -> RunHistory:
    return request.param()


async def _run_pipeline(history: RunHistory, value: int) -> Any:
    """Run a tiny pipeline against the given history and return the result."""
    with Tapestry(history=history) as t:
        p = Parameter("x", int, _config=KnotConfig(id="x"))
        d = _f(x=p, _config=KnotConfig(id="d"))
    return await t.run(RunRequest(parameters={"x": value}))


async def test_history_record_and_fetch_run(history):
    result = await _run_pipeline(history, 5)
    fetched = await history.get_run(result.run_id)
    assert fetched is not None
    assert fetched.run_id == result.run_id
    # A history keeps output hashes (PIR-904); values come through a store.
    assert fetched.outputs.output_hashes == result.outputs.output_hashes
    assert [row.knot_id for row in fetched.lineage] == [row.knot_id for row in result.lineage]


async def test_history_returns_none_for_unknown_run(history):
    fetched = await history.get_run("does-not-exist")
    assert fetched is None


async def test_history_query_by_knot_id_across_runs(history):
    await _run_pipeline(history, 1)
    await _run_pipeline(history, 2)
    matches = await history.query_lineage_by_knot_id("d")
    assert len(matches) == 2


async def test_history_latest_lineage_by_knot_id_is_the_most_recently_finished(history):
    """``query_latest_lineage_by_knot_id`` returns the row with the greatest
    ``finished_at`` across runs -- the second run's, here -- as one record."""
    # Arrange: a coarse clock could stamp both runs' rows in the same tick,
    # which would make "latest" a tie the backend breaks arbitrarily.
    first = await _run_pipeline(history, 1)
    await asyncio.sleep(0.002)
    second = await _run_pipeline(history, 2)

    # Act
    latest = await history.query_latest_lineage_by_knot_id("d")

    # Assert
    assert latest is not None
    assert latest.knot_id == "d"
    assert latest.run_id == second.run_id
    assert latest.run_id != first.run_id
    assert latest.finished_at >= max(
        row.finished_at for row in await history.query_lineage_by_knot_id("d")
    )


async def test_history_latest_lineage_by_knot_id_is_none_for_an_unknown_knot(history):
    await _run_pipeline(history, 1)
    assert await history.query_latest_lineage_by_knot_id("never-ran") is None


async def test_history_query_by_output_hash_finds_duplicates(history):
    """Two runs with the same input produce the same output hash and
    must be findable by that hash."""
    r1 = await _run_pipeline(history, 5)
    await _run_pipeline(history, 5)
    target = next(rec.output_hash for rec in r1.lineage if rec.knot_id == "d")
    matches = await history.query_lineage_by_output_hash(target)
    # Both runs of d should share this hash.
    d_records = [m for m in matches if m.knot_id == "d"]
    assert len(d_records) == 2


async def test_history_children_of_finds_child_runs_by_parent_run_id(history):
    """A run recorded with ``_parent_run_id`` is returned by ``children_of``."""
    parent = await _run_pipeline(history, 1)
    with Tapestry(history=history) as t:
        p = Parameter("x", int, _config=KnotConfig(id="x"))
        _f(x=p, _config=KnotConfig(id="d"))
    child = await t.run(RunRequest(parameters={"x": 2}), _parent_run_id=parent.run_id)

    children = await history.children_of(parent.run_id)

    assert {c.run_id for c in children} == {child.run_id}


async def test_history_children_of_returns_empty_for_run_with_no_children(history):
    result = await _run_pipeline(history, 3)
    assert await history.children_of(result.run_id) == []


async def test_history_query_by_input_hash_finds_consumers(history):
    """A value produced in run A and consumed in run B is reachable by
    input-hash query."""
    r1 = await _run_pipeline(history, 4)
    r2 = await _run_pipeline(history, 4)
    # The d-knot in both runs consumed the same input (param x = 4 →
    # same hash).
    x_hash_r1 = next(rec.output_hash for rec in r1.lineage if rec.knot_id == "x")
    x_hash_r2 = next(rec.output_hash for rec in r2.lineage if rec.knot_id == "x")
    assert x_hash_r1 == x_hash_r2
    consumers = await history.query_lineage_by_input_hash(x_hash_r1)
    consumer_ids = {c.knot_id for c in consumers}
    assert "d" in consumer_ids


async def test_history_records_non_json_outputs_as_hashes(
    history, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """PIR-878: an opaque ``Payload`` and non-UTF-8 bytes record on every
    backend; the read-back ``outputs`` is the tagged audit view, lineage and
    ``compare_runs`` are unchanged, and replay serves the typed values from the
    ``DataStore``.  (The in-memory history round-trips via the suite conftest.)
    """
    from pirn.backends.local_disk_data_store import LocalDiskDataStore

    monkeypatch.setenv("PIRN_ALLOW_UNSIGNED", "1")
    await AuditViewScenario.record_and_check(
        history, LocalDiskDataStore(tmp_path, allow_unsigned=True)
    )


async def test_history_records_a_numpy_output_as_a_shape_descriptor(
    history, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A numpy array is written as ``{"__pirn_value__", "shape", "dtype"}`` —
    never its contents — and replay still serves the array itself."""
    pytest.importorskip("numpy")
    from pirn.backends.local_disk_data_store import LocalDiskDataStore

    monkeypatch.setenv("PIRN_ALLOW_UNSIGNED", "1")
    await AuditViewScenario.record_and_check(
        history, LocalDiskDataStore(tmp_path, allow_unsigned=True), with_array=True
    )


async def test_history_reads_back_awkward_values_and_never_writes_a_secret(history):
    """NUL, a too-wide int and a lone surrogate record and read back (no poison
    row); a ``CredentialRef``'s secret is never written, wherever it sits."""
    await AuditViewScenario.record_awkward_and_read_back(history)


# --------------------------------------------------- DataStore tests


@pytest.fixture
def data_store(request, tmp_path: Path) -> DataStore:
    """Parametrize without using request.param so we can pass tmp_path
    for the disk store.  Driven by an indirect fixture below."""
    factory = request.param
    if factory is _disk_data_store:
        return factory(tmp_path)
    return factory()


@pytest.mark.parametrize(
    "data_store",
    [_in_memory_data_store, _disk_data_store],
    indirect=True,
)
async def test_data_store_put_and_get(data_store):
    await data_store.put("sha256:hello", {"x": 1})
    assert await data_store.get("sha256:hello") == {"x": 1}


@pytest.mark.parametrize(
    "data_store",
    [_in_memory_data_store, _disk_data_store],
    indirect=True,
)
async def test_data_store_has_reflects_presence(data_store):
    assert not await data_store.has("sha256:abc")
    await data_store.put("sha256:abc", 42)
    assert await data_store.has("sha256:abc")


@pytest.mark.parametrize(
    "data_store",
    [_in_memory_data_store, _disk_data_store],
    indirect=True,
)
async def test_data_store_scrub_removes(data_store):
    await data_store.put("sha256:gone", 1)
    await data_store.scrub("sha256:gone")
    assert not await data_store.has("sha256:gone")


@pytest.mark.parametrize(
    "data_store",
    [_in_memory_data_store, _disk_data_store],
    indirect=True,
)
async def test_data_store_get_missing_raises_keyerror(data_store):
    with pytest.raises(KeyError):
        await data_store.get("sha256:nope")


@pytest.mark.parametrize(
    "data_store",
    [_in_memory_data_store, _disk_data_store],
    indirect=True,
)
async def test_data_store_overwrite(data_store):
    await data_store.put("sha256:k", "first")
    await data_store.put("sha256:k", "second")
    assert await data_store.get("sha256:k") == "second"


# ------------------------------------ Cross-backend hash determinism


async def test_lineage_hashes_stable_across_backends():
    """The same pipeline run against InMemory vs SQLite vs DuckDB
    produces the same content hashes — that's the whole point of
    content addressing."""

    async def collect_hashes(history_factory):
        history = history_factory()
        result = await _run_pipeline(history, 7)
        return {rec.knot_id: rec.output_hash for rec in result.lineage}

    pytest.importorskip("duckdb")
    in_mem = await collect_hashes(InMemoryHistory)
    from pirn.backends.sqlite.sqlite_history import SQLiteHistory

    sqlite = await collect_hashes(SQLiteHistory)
    from pirn.backends.duckdb_history import DuckDBHistory

    duck = await collect_hashes(DuckDBHistory)

    assert in_mem == sqlite == duck


# --------------------------------- Backend roles are distinct (PIR-793)
#
# WS8 planning asserted that adopting the ``DataStore`` vocabulary meant
# "SQLite/Postgres/Valkey/disk/S3 backends come for free". That is false:
# ``SQLiteStore`` and ``PostgresStore`` implement ``TapestryStore``, which is
# a different interface, so they are not data stores at all. These two tests
# make the true statement executable so the confusion cannot quietly return.
#
# If core ever *does* ship a SQLite or Postgres ``DataStore``, these tests are
# supposed to fail — that is a deliberate product decision, and updating them
# (plus the roster in ``pirn/backends/__init__.py`` and ``docs/guides/
# backends.md``) is part of shipping it. A failure here is not a bug to
# silence.


def test_sqlite_and_postgres_stores_are_tapestry_stores_not_data_stores():
    from pirn.backends.postgres.postgres_store import PostgresStore
    from pirn.backends.sqlite.sqlite_store import SQLiteStore

    for cls in (SQLiteStore, PostgresStore):
        assert issubclass(cls, TapestryStore), f"{cls.__name__} must be a TapestryStore"
        assert not issubclass(cls, DataStore), (
            f"{cls.__name__} is a TapestryStore, not a DataStore — the two interfaces are unrelated"
        )


def test_shipped_data_store_roster_is_closed():
    """The six classes below are every ``DataStore`` core ships.

    The second half walks the SQLite and Postgres backend packages and asserts
    they define no ``DataStore`` at all, which is what actually catches a new
    one appearing.
    """
    import importlib
    import inspect
    import pkgutil

    from pirn.backends.azure_blob_data_store import AzureBlobDataStore
    from pirn.backends.gcs_data_store import GCSDataStore
    from pirn.backends.local_disk_data_store import LocalDiskDataStore
    from pirn.backends.s3_data_store import S3DataStore
    from pirn.backends.valkey.valkey_data_store import ValKeyDataStore

    shipped = {
        InMemoryDataStore,
        LocalDiskDataStore,
        S3DataStore,
        GCSDataStore,
        AzureBlobDataStore,
        ValKeyDataStore,
    }
    for cls in shipped:
        assert issubclass(cls, DataStore), f"{cls.__name__} must be a DataStore"

    for package_name in ("pirn.backends.sqlite", "pirn.backends.postgres"):
        package = importlib.import_module(package_name)
        modules = [package]
        for _, name, _ in pkgutil.iter_modules(package.__path__):
            modules.append(importlib.import_module(f"{package_name}.{name}"))
        for module in modules:
            for attr, obj in vars(module).items():
                if not inspect.isclass(obj) or not obj.__module__.startswith(package_name):
                    continue
                assert not issubclass(obj, DataStore), (
                    f"{package_name} now defines a DataStore ({attr}). If that is "
                    f"intended, update this test, the roster table in "
                    f"pirn/backends/__init__.py, and docs/guides/backends.md."
                )
