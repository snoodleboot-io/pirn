"""Tests for the upserter's concurrent delta writes (PIR-872 decision 9).

The writes and deletes of one document run concurrently through
``DeltaWriteWindow``, and every one in flight beyond the first holds a slot of
the run's admission gate under the calling knot's identity. These tests count
concurrency with a store whose every operation takes real (small) time, and
assert three things: the in-flight count never exceeds the group limit (or the
default outside a run), the stored result is what the plan says, and the first
failure cancels the rest, leaves the manifest alone and returns every slot.
"""

from __future__ import annotations

import asyncio
import re
import time
import unittest
from collections.abc import AsyncIterator, Mapping, Sequence
from contextvars import Token
from typing import Any

from pirn.core.concurrency.concurrency_limits import ConcurrencyLimits
from pirn.core.content_hasher import ContentHasher
from pirn.core.execution_plane import ExecutionPlane
from pirn.core.identity.identity_resolver import IdentityResolver
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.run_context_vars import RunContextVars
from pirn.core.run_request import RunRequest
from pirn.engine.admission.limited_admission import LimitedAdmission
from pirn.engine.dispatchers.local_dispatcher import LocalDispatcher
from pirn.tapestry import Tapestry

from pirn_agents.memory.stores.memory_store import MemoryStore
from pirn_agents.specializations.document_processing.chunking.chunk import Chunk
from pirn_agents.specializations.document_processing.chunking.fixed_size_chunking_strategy import (
    FixedSizeChunkingStrategy,
)
from pirn_agents.specializations.document_processing.incremental.delta_write_window import (
    DeltaWriteWindow,
)
from pirn_agents.specializations.document_processing.incremental.incremental_upserter import (
    IncrementalUpserter,
)
from pirn_agents.specializations.document_processing.ingestion_pipeline import IngestionPipeline
from pirn_agents.specializations.document_processing.ingestion_report import IngestionReport
from pirn_agents.specializations.document_processing.loaders.markdown_loader import (
    MarkdownLoader,
)
from pirn_agents.specializations.document_processing.sources.source_connector import (
    SourceConnector,
)
from pirn_agents.specializations.document_processing.sources.source_document import (
    SourceDocument,
)
from tests.specializations.conftest import StubEmbeddingProvider


class _LatencyStore(MemoryStore):
    """Dict store whose writes and deletes each take ``latency`` seconds.

    Counts how many are in flight at once (``peak``) and how many were
    cancelled. A key in ``fail_keys`` raises at once instead of sleeping.
    """

    def __init__(self, latency: float = 0.005, fail_keys: frozenset[str] = frozenset()) -> None:
        self.entries: dict[str, Mapping[str, Any]] = {}
        self.latency = latency
        self.fail_keys = fail_keys
        self.in_flight = 0
        self.peak = 0
        self.cancelled = 0

    async def _occupy(self, key: str) -> None:
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        try:
            if key in self.fail_keys:
                raise OSError(f"store write failed for {key}")
            await asyncio.sleep(self.latency)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        finally:
            self.in_flight -= 1

    async def store(self, key: str, value: Mapping[str, Any]) -> None:
        await self._occupy(key)
        self.entries[key] = dict(value)

    async def retrieve(self, key: str) -> Mapping[str, Any] | None:
        return self.entries.get(key)

    async def search(self, query: str, *, top_k: int = 10) -> Sequence[Mapping[str, Any]]:
        return list(self.entries.values())[:top_k]

    async def forget(self, key: str) -> None:
        await self._occupy(key)
        self.entries.pop(key, None)

    async def close(self) -> None:
        return None


class _StubSource(SourceConnector):
    def __init__(self, documents: Sequence[SourceDocument]) -> None:
        self._documents = list(documents)

    async def fetch(self) -> AsyncIterator[SourceDocument]:
        for document in self._documents:
            yield document

    @property
    def errors(self) -> tuple[tuple[str, str], ...]:
        return ()


class _Nobody(IdentityResolver):
    def resolve(self) -> str | None:
        return None


class _Writer(Knot):
    """A knot in group ``g``; the window takes extra slots under its identity."""

    async def process(self, **_: Any) -> int:
        return 0


def _chunks(texts: Sequence[str]) -> list[Chunk]:
    return [Chunk(text=text, index=index) for index, text in enumerate(texts)]


def _texts(count: int, tag: str = "chunk") -> list[str]:
    return [f"{tag}-{index}" for index in range(count)]


def _key(doc_id: str, text: str) -> str:
    return f"{doc_id}:{ContentHasher.hash(text, strict=True)}"


def _upserter(store: MemoryStore) -> IncrementalUpserter:
    return IncrementalUpserter(store=store, embedder=StubEmbeddingProvider(dimension=3))


class TestOutsideARun(unittest.IsolatedAsyncioTestCase):
    async def test_in_flight_never_exceeds_the_default_limit(self) -> None:
        store = _LatencyStore()
        await _upserter(store).upsert("doc", _chunks(_texts(50)))
        assert store.peak == DeltaWriteWindow.default_limit

    async def test_fewer_operations_than_the_limit_all_run_at_once(self) -> None:
        store = _LatencyStore()
        await _upserter(store).upsert("doc", _chunks(_texts(3)))
        assert store.peak == 3

    async def test_results_are_what_the_plan_says(self) -> None:
        store = _LatencyStore()
        upserter = _upserter(store)
        first = _texts(30)
        await upserter.upsert("doc", _chunks(first))
        second = first[:10] + _texts(15, "new")
        plan = await upserter.upsert("doc", _chunks(second))

        assert (plan.embedded_count, plan.unchanged_count, plan.removed_count) == (15, 10, 20)
        expected = {_key("doc", text) for text in second} | {"doc:manifest"}
        assert set(store.entries) == expected
        manifest = store.entries["doc:manifest"]
        assert manifest["chunk_hashes"] == [
            ContentHasher.hash(text, strict=True) for text in second
        ]
        for index, text in enumerate(second[10:], start=10):
            record = store.entries[_key("doc", text)]
            assert record["text"] == text
            assert record["chunk_index"] == index

    async def test_first_failure_cancels_the_rest_and_keeps_the_manifest(self) -> None:
        store = _LatencyStore()
        upserter = _upserter(store)
        await upserter.upsert("doc", _chunks(["kept"]))
        before = dict(store.entries["doc:manifest"])

        texts = _texts(40)
        store.latency = 5.0
        store.fail_keys = frozenset({_key("doc", texts[3]), _key("doc", texts[6])})
        started = time.perf_counter()
        with self.assertRaisesRegex(OSError, re.escape(_key("doc", texts[3]))):
            await upserter.upsert("doc", _chunks(texts))

        assert time.perf_counter() - started < 1.0, "the slow writes were awaited, not cancelled"
        assert store.cancelled > 0
        assert store.in_flight == 0
        assert store.entries["doc:manifest"] == before
        current = asyncio.current_task()
        assert [task for task in asyncio.all_tasks() if task is not current] == []


class TestInsideAGroup(unittest.IsolatedAsyncioTestCase):
    """The window against a real ``LimitedAdmission``, published as the run's plane."""

    def setUp(self) -> None:
        self.gate = LimitedAdmission(ConcurrencyLimits(groups={"g": 4}))
        plane = ExecutionPlane(
            dispatcher=LocalDispatcher(),
            gate=self.gate,
            limits=self.gate.limits,
            admission_observers=(),
            replay=None,
            identity_resolver=_Nobody(),
        )
        self.token: Token[ExecutionPlane | None] = RunContextVars.execution_plane.set(plane)
        with Tapestry():
            self.knot = _Writer(_config=KnotConfig(id="writer", concurrency_group="g"))
        # The engine admitted the knot itself before its process() ran.
        own = self.gate.try_admit(self.knot)
        assert own is not None

    def tearDown(self) -> None:
        RunContextVars.execution_plane.reset(self.token)

    async def test_in_flight_is_bounded_by_the_group_limit(self) -> None:
        store = _LatencyStore()
        await _upserter(store).upsert("doc", _chunks(_texts(50)), knot=self.knot)
        assert store.peak == 4
        assert self.gate.in_flight_in("g") == 1, "extra slots were not given back"

    async def test_writes_share_the_group_with_other_knots(self) -> None:
        with Tapestry():
            sibling = _Writer(_config=KnotConfig(id="sibling", concurrency_group="g"))
        held = [self.gate.try_admit(sibling), self.gate.try_admit(sibling)]
        assert all(ticket is not None for ticket in held)

        store = _LatencyStore()
        await _upserter(store).upsert("doc", _chunks(_texts(50)), knot=self.knot)
        assert store.peak == 2, "only the one free slot plus the knot's own may write"

    async def test_a_full_group_still_writes_in_the_knots_own_slot(self) -> None:
        with Tapestry():
            sibling = _Writer(_config=KnotConfig(id="sibling", concurrency_group="g"))
        for _ in range(3):
            assert self.gate.try_admit(sibling) is not None

        store = _LatencyStore()
        await _upserter(store).upsert("doc", _chunks(_texts(10)), knot=self.knot)
        assert store.peak == 1
        assert len(store.entries) == 11

    async def test_a_failure_gives_every_extra_slot_back(self) -> None:
        texts = _texts(40)
        store = _LatencyStore(latency=5.0, fail_keys=frozenset({_key("doc", texts[2])}))
        with self.assertRaises(OSError):
            await _upserter(store).upsert("doc", _chunks(texts), knot=self.knot)
        assert store.cancelled > 0
        assert self.gate.in_flight_in("g") == 1

    async def test_cancelling_the_caller_gives_every_extra_slot_back(self) -> None:
        store = _LatencyStore(latency=5.0)
        task = asyncio.create_task(
            _upserter(store).upsert("doc", _chunks(_texts(40)), knot=self.knot)
        )
        while store.in_flight < 4:
            await asyncio.sleep(0)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        assert store.in_flight == 0
        assert self.gate.in_flight_in("g") == 1


class TestThroughTheIngestionPipeline(unittest.IsolatedAsyncioTestCase):
    """End to end: the ``ingest_docs`` group bounds every write of every document."""

    async def _ingest(self, store: _LatencyStore, documents: int, cap: int) -> IngestionReport:
        body = " ".join(_texts(60, "w")).encode("utf-8")
        sources = [
            SourceDocument.create(source_id=f"d{index}", data=body) for index in range(documents)
        ]
        with Tapestry() as tapestry:
            IngestionPipeline(
                source_connector=_StubSource(sources),
                loader=MarkdownLoader(),
                chunking_strategy=FixedSizeChunkingStrategy(chunk_size=16, chunk_overlap=0),
                upserter=_upserter(store),
                max_concurrency=cap,
                _config=KnotConfig(id="ingest"),
            )
        run = await tapestry.run(RunRequest())
        assert run.succeeded
        report = run.outputs["ingest"]
        assert isinstance(report, IngestionReport)
        return report

    async def test_one_document_uses_the_whole_group(self) -> None:
        store = _LatencyStore()
        report = await self._ingest(store, documents=1, cap=4)
        assert report.chunks_embedded > 4
        assert store.peak == 4

    async def test_many_documents_share_the_group(self) -> None:
        store = _LatencyStore()
        report = await self._ingest(store, documents=5, cap=3)
        assert report.documents_processed == 5
        assert 1 < store.peak <= 3


if __name__ == "__main__":
    unittest.main()
