"""Tests for the source connectors (F25-S3): object store, web crawl, dedup.

Uses in-memory stub doubles for the backends — a stub ``ObjectStore`` and an
``HttpConnector`` wrapping a fake streaming client — so no real service or
network is touched. Covers happy path, content-hash dedup, and isolated
per-object failures (auth / rate limit).
"""

from __future__ import annotations

import unittest
from collections.abc import AsyncIterator, Sequence
from typing import Any
from urllib.parse import urlparse

from pirn.connectors.http_connector import HttpConnector
from pirn.connectors.object_store import ObjectStore
from pirn.core.content_hasher import ContentHasher
from pirn.security.vetted_endpoint import VettedEndpoint

from pirn_agents.specializations.document_processing.sources.content_hash_deduplicator import (
    ContentHashDeduplicator,
)
from pirn_agents.specializations.document_processing.sources.object_store_source_connector import (
    ObjectStoreSourceConnector,
)
from pirn_agents.specializations.document_processing.sources.web_crawl_source_connector import (
    WebCrawlSourceConnector,
)


async def _iter_bytes(chunk: bytes) -> AsyncIterator[bytes]:
    yield chunk


async def _iter_keys(keys: Sequence[str]) -> AsyncIterator[str]:
    for key in keys:
        yield key


class _StubBlobStore(ObjectStore):
    """In-memory object store; raises on keys listed in ``fail_keys``.

    Follows core's ObjectStore contract: ``get``/``list`` are awaited and return
    an async iterator, rather than being async generators themselves.
    """

    def __init__(self, objects: dict[str, bytes], *, fail_keys: Sequence[str] = ()) -> None:
        self._objects = dict(objects)
        self._fail = set(fail_keys)

    async def get(self, key: str) -> AsyncIterator[bytes]:
        self._validate_key(key)
        if key in self._fail:
            raise RuntimeError("auth denied")
        return _iter_bytes(self._objects[key])

    async def put(self, key: str, body: AsyncIterator[bytes] | bytes) -> None:
        self._validate_key(key)
        if isinstance(body, (bytes, bytearray)):
            self._objects[key] = bytes(body)
            return
        self._objects[key] = b"".join([chunk async for chunk in body])

    async def delete(self, key: str) -> None:
        self._validate_key(key)
        self._objects.pop(key, None)

    async def list(self, prefix: str = "") -> AsyncIterator[str]:
        return _iter_keys(sorted(k for k in self._objects if k.startswith(prefix)))


class _FakeStreamCtx:
    """Async context manager mimicking ``httpx``'s streaming response."""

    def __init__(self, payload: bytes | Exception) -> None:
        self._payload = payload

    async def __aenter__(self) -> _FakeStreamCtx:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self

    async def __aexit__(self, *_exc: object) -> bool:
        return False

    async def aiter_bytes(self) -> AsyncIterator[bytes]:
        assert isinstance(self._payload, bytes)
        yield self._payload


class _FakeHttpClient:
    """Fake httpx-compatible client mapping URL -> bytes or exception."""

    def __init__(self, responses: dict[str, bytes | Exception]) -> None:
        self._responses = responses

    def stream(self, _method: str, url: str, **_: Any) -> _FakeStreamCtx:
        return _FakeStreamCtx(self._responses[url])

    async def aclose(self) -> None:
        return None


def _approve(url: str) -> VettedEndpoint:
    # Approve the URL without rewriting it: address == hostname, so the pinned URL
    # is unchanged and the fake client's URL-keyed responses still match. This test
    # is about crawling, not pinning; it just needs the egress policy to pass.
    host = urlparse(url).hostname or ""
    return VettedEndpoint(hostname=host, address=host)


def _http_connector(responses: dict[str, bytes | Exception]) -> HttpConnector:
    return HttpConnector(client=_FakeHttpClient(responses), egress_policy=_approve)


class TestContentHashDeduplicator(unittest.TestCase):
    def test_first_seen_is_new_then_duplicate(self) -> None:
        dedup = ContentHashDeduplicator()
        assert dedup.is_new(b"hello") is True
        assert dedup.is_new(b"hello") is False
        assert dedup.is_new(b"world") is True
        assert dedup.seen_count == 2

    def test_digest_is_cores_content_hash(self) -> None:
        """The dedup key is core's hash, so it agrees with every other identity key."""
        assert ContentHashDeduplicator.digest(b"abc") == ContentHasher.hash(b"abc")
        assert ContentHashDeduplicator.digest(b"abc") != ContentHashDeduplicator.digest(b"abd")


class TestObjectStoreSourceConnector(unittest.IsolatedAsyncioTestCase):
    async def test_yields_documents_with_hashes(self) -> None:
        store = _StubBlobStore({"docs/a.txt": b"alpha", "docs/b.txt": b"beta"})
        connector = ObjectStoreSourceConnector(blob_store=store, prefix="docs/")
        docs = [doc async for doc in connector.fetch()]
        assert [d.source_id for d in docs] == ["docs/a.txt", "docs/b.txt"]
        assert all(d.content_hash for d in docs)
        assert docs[0].metadata["source"] == "object_store"

    async def test_content_hash_dedup_skips_identical(self) -> None:
        store = _StubBlobStore({"a": b"same", "b": b"same", "c": b"other"})
        connector = ObjectStoreSourceConnector(blob_store=store)
        docs = [doc async for doc in connector.fetch()]
        assert {d.data for d in docs} == {b"same", b"other"}
        assert len(docs) == 2

    async def test_read_failure_recorded_not_raised(self) -> None:
        store = _StubBlobStore({"ok": b"x", "bad": b"y"}, fail_keys=["bad"])
        connector = ObjectStoreSourceConnector(blob_store=store)
        docs = [doc async for doc in connector.fetch()]
        assert [d.source_id for d in docs] == ["ok"]
        assert connector.errors == (("bad", "auth denied"),)

    def test_wrong_blob_store_type_rejected(self) -> None:
        with self.assertRaisesRegex(TypeError, "must be an ObjectStore"):
            ObjectStoreSourceConnector(blob_store=object())  # pyright: ignore[reportArgumentType]  # bare object() stands in for blob store: constructor must reject


class TestWebCrawlSourceConnector(unittest.IsolatedAsyncioTestCase):
    async def test_yields_documents(self) -> None:
        connector = _http_connector({"http://x/a": b"AAA", "http://x/b": b"BBB"})
        crawl = WebCrawlSourceConnector(connector=connector, urls=["http://x/a", "http://x/b"])
        docs = [doc async for doc in crawl.fetch()]
        assert [d.source_id for d in docs] == ["http://x/a", "http://x/b"]
        assert docs[0].metadata["source"] == "web_crawl"

    async def test_rate_limit_failure_isolated(self) -> None:
        connector = _http_connector(
            {"http://x/ok": b"data", "http://x/429": RuntimeError("429 rate limited")}
        )
        crawl = WebCrawlSourceConnector(connector=connector, urls=["http://x/ok", "http://x/429"])
        docs = [doc async for doc in crawl.fetch()]
        assert [d.source_id for d in docs] == ["http://x/ok"]
        assert crawl.errors[0][0] == "http://x/429"
        assert "429" in crawl.errors[0][1]

    async def test_shared_deduplicator_across_connectors(self) -> None:
        dedup = ContentHashDeduplicator()
        store = _StubBlobStore({"a": b"shared"})
        obj = ObjectStoreSourceConnector(blob_store=store, deduplicator=dedup)
        first = [doc async for doc in obj.fetch()]
        assert len(first) == 1
        crawl = WebCrawlSourceConnector(
            connector=_http_connector({"http://x": b"shared"}),
            urls=["http://x"],
            deduplicator=dedup,
        )
        second = [doc async for doc in crawl.fetch()]
        assert second == []  # identical content already seen by the shared dedup

    def test_wrong_connector_type_rejected(self) -> None:
        with self.assertRaisesRegex(TypeError, "must be an HttpConnector"):
            WebCrawlSourceConnector(connector=object(), urls=[])  # pyright: ignore[reportArgumentType]  # bare object() stands in for connector: constructor must reject


if __name__ == "__main__":
    unittest.main()
