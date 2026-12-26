"""Unit tests for :class:`S3Store` using a stub boto3-like client.

The stub mirrors the small slice of the boto3 S3 client surface the store
calls. Real-AWS integration tests live under ``tests/integration`` behind
the ``needs_s3`` marker.
"""

from __future__ import annotations

import unittest
from collections.abc import AsyncIterator
from typing import Any

from pirn.connectors.object_storage.s3_config import S3Config
from pirn.connectors.object_storage.s3_store import S3Store
from pirn.connectors.object_store import ObjectStore
from tests.unit.domains.connectors.object_storage.sdk_errors import SdkErrors

# ─────────────────────────────────────────────────────────── stub client


class _StreamBody:
    """Mimics the streaming body returned by boto3's ``get_object``."""

    def __init__(self, data: bytes) -> None:
        self._buf = data
        self._closed = False

    async def read(self, n: int) -> bytes:
        chunk, self._buf = self._buf[:n], self._buf[n:]
        return chunk

    def close(self) -> None:
        self._closed = True


class StubS3Client:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        self.calls.append(("get", {"Bucket": Bucket, "Key": Key}))
        if (Bucket, Key) not in self.objects:
            raise FileNotFoundError(f"s3://{Bucket}/{Key}: no such key")
        return {"Body": _StreamBody(self.objects[(Bucket, Key)])}

    async def put_object(self, *, Bucket: str, Key: str, Body: bytes) -> dict[str, Any]:
        self.calls.append(("put", {"Bucket": Bucket, "Key": Key, "size": len(Body)}))
        self.objects[(Bucket, Key)] = Body
        return {"ETag": '"stub"'}

    async def delete_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        self.calls.append(("delete", {"Bucket": Bucket, "Key": Key}))
        self.objects.pop((Bucket, Key), None)
        return {}

    async def list_objects_v2(
        self,
        *,
        Bucket: str,
        Prefix: str = "",
        ContinuationToken: str | None = None,
    ) -> dict[str, Any]:
        keys = sorted(k for (b, k) in self.objects if b == Bucket and k.startswith(Prefix))
        return {
            "Contents": [{"Key": k} for k in keys],
            "IsTruncated": False,
        }


# ─────────────────────────────────────────────────────────────── helpers


async def _drain(it: AsyncIterator[bytes]) -> bytes:
    chunks: list[bytes] = []
    async for c in it:
        chunks.append(c)
    return b"".join(chunks)


async def _from_chunks(chunks: list[bytes]) -> AsyncIterator[bytes]:
    for c in chunks:
        yield c


# ─────────────────────────────────────────────────────────────── fixtures


# ────────────────────────────────────────────────────────── conformance


class _StandaloneTests(unittest.TestCase):
    def test_implements_object_store(self) -> None:
        stub = StubS3Client()
        store = S3Store(S3Config(bucket="b"), client=stub)
        assert isinstance(store, ObjectStore)

    def test_construction_requires_bucket(self) -> None:
        with self.assertRaisesRegex(ValueError, "bucket is required"):
            S3Store(S3Config(bucket=""), client=StubS3Client())


# ───────────────────────────────────────────────────────────── round-trip


class TestRoundTrip(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.stub = StubS3Client()

        self.store = S3Store(S3Config(bucket="my-bucket", chunk_size=4), client=self.stub)

    async def test_put_then_get(self) -> None:
        store = self.store
        stub = self.stub
        await store.put("k.bin", b"hello world")
        assert await _drain(await store.get("k.bin")) == b"hello world"

    async def test_streaming_read_uses_chunk_size(self) -> None:
        store = self.store
        await store.put("big.bin", b"0123456789ABCDEF")
        chunks: list[bytes] = []
        async for c in await store.get("big.bin"):
            chunks.append(c)
        assert all(len(c) <= 4 for c in chunks)
        assert b"".join(chunks) == b"0123456789ABCDEF"

    async def test_streaming_write_from_iterator(self) -> None:
        store = self.store
        stub = self.stub
        await store.put("stream", _from_chunks([b"a", b"b", b"c"]))
        assert stub.objects[("my-bucket", "stream")] == b"abc"

    async def test_delete_removes_key(self) -> None:
        store = self.store
        stub = self.stub
        await store.put("k", b"x")
        await store.delete("k")
        assert ("my-bucket", "k") not in stub.objects


# ─────────────────────────────────────────────────────────── list / pagination


class TestList(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.stub = StubS3Client()

        self.store = S3Store(S3Config(bucket="my-bucket", chunk_size=4), client=self.stub)

    async def test_lists_all_keys_under_prefix(self) -> None:
        store = self.store
        await store.put("users/alice.json", b"{}")
        await store.put("users/bob.json", b"{}")
        await store.put("orders/1.json", b"{}")

        keys: list[str] = []
        async for k in await store.list("users/"):
            keys.append(k)
        assert keys == ["users/alice.json", "users/bob.json"]


# ──────────────────────────────────────────────────────────── key validation


class TestKeyValidation(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.stub = StubS3Client()

        self.store = S3Store(S3Config(bucket="my-bucket", chunk_size=4), client=self.stub)

    async def test_rejects_empty_key(self) -> None:
        store = self.store
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await store.put("", b"x")

    async def test_rejects_nul_byte(self) -> None:
        store = self.store
        with self.assertRaisesRegex(ValueError, "NUL"):
            await store.put("a\x00b", b"x")

    async def test_rejects_leading_slash(self) -> None:
        store = self.store
        with self.assertRaisesRegex(ValueError, "must not start"):
            await store.put("/key", b"x")

    async def test_rejects_dotdot_segment(self) -> None:
        store = self.store
        with self.assertRaisesRegex(ValueError, r"\.\."):
            await store.put("a/../b", b"x")


# ───────────────────────────────────────────────────────────── log safety


class TestLogSafety(unittest.TestCase):
    def test_repr_redacts_secret_access_key(self) -> None:
        cfg = S3Config(
            bucket="b",
            access_key_id="AKIA1234",
            secret_access_key="VERY-SECRET",
            session_token="SESSION-TOKEN",
        )
        text = repr(cfg)
        assert "VERY-SECRET" not in text
        assert "SESSION-TOKEN" not in text
        # Bucket and access key id are not credentials per IAM convention.
        assert "AKIA1234" in text or "<redacted>" in text  # acceptable either way

    def test_audit_dict_redacts_secret(self) -> None:
        cfg = S3Config(bucket="b", secret_access_key="leaked-secret")
        d = cfg.to_audit_dict()
        assert d["secret_access_key"] == "<redacted>"
        assert "leaked-secret" not in str(d)


# ───────────────────────────────────────────────────────────── propagation


class TestErrorPropagation(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.stub = StubS3Client()

        self.store = S3Store(S3Config(bucket="my-bucket", chunk_size=4), client=self.stub)

    async def test_get_missing_key_raises(self) -> None:
        store = self.store
        with self.assertRaises(FileNotFoundError):
            await _drain(await store.get("nope.txt"))

    async def test_rejects_non_bytes_in_iterator(self) -> None:
        store = self.store

        async def bad() -> AsyncIterator[bytes]:
            yield "not bytes"  # pyright: ignore[reportReturnType]  # yields str on purpose: store must reject non-bytes

        with self.assertRaisesRegex(TypeError, "must yield bytes"):
            await store.put("k", bad())


# ──────────────────────────────────────────────────────── exists (PIR-869)


class _HeadStubS3Client(StubS3Client):
    """Adds ``head_object`` so ``exists`` can be exercised."""

    def __init__(self, *, deny: bool = False) -> None:
        super().__init__()
        self._deny = deny

    async def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        if self._deny:
            raise SdkErrors.s3("AccessDenied")
        if (Bucket, Key) not in self.objects:
            raise SdkErrors.s3("404")
        return {"ContentLength": len(self.objects[(Bucket, Key)])}


class TestExists(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.enterContext(SdkErrors.installed())

    async def test_true_after_put_false_after_delete(self) -> None:
        store = S3Store(S3Config(bucket="b"), client=_HeadStubS3Client())
        self.assertFalse(await store.exists("k"))
        await store.put("k", b"x")
        self.assertTrue(await store.exists("k"))
        await store.delete("k")
        self.assertFalse(await store.exists("k"))

    async def test_non_not_found_errors_propagate(self) -> None:
        store = S3Store(S3Config(bucket="b"), client=_HeadStubS3Client(deny=True))
        with self.assertRaisesRegex(Exception, "AccessDenied"):
            await store.exists("k")

    def test_is_not_found_classifies_sdk_error_codes(self) -> None:
        store = S3Store(S3Config(bucket="b"), client=StubS3Client())
        for code in ("NoSuchKey", "404", "NotFound"):
            with self.subTest(code=code):
                self.assertTrue(store.is_not_found(SdkErrors.s3(code)))
        self.assertFalse(store.is_not_found(SdkErrors.s3("AccessDenied")))

    def test_is_not_found_ignores_message_text(self) -> None:
        # A hash-named key routinely contains "404"; that is not a missing object.
        store = S3Store(S3Config(bucket="b"), client=StubS3Client())
        self.assertFalse(store.is_not_found(Exception("timeout reading pirn/data/ab404cd")))
        self.assertFalse(store.is_not_found(Exception("NoSuchKey")))
        self.assertFalse(store.is_not_found(SdkErrors.s3("SlowDown")))


class TestInjectedSession(unittest.IsolatedAsyncioTestCase):
    """A ``session`` is asked for one client on first use and released on ``close``."""

    async def test_session_client_opened_once_and_closed_once(self) -> None:
        from unittest.mock import AsyncMock, MagicMock

        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=StubS3Client())
        ctx.__aexit__ = AsyncMock(return_value=False)
        session = MagicMock()
        session.client = MagicMock(return_value=ctx)

        store = S3Store(S3Config(bucket="b", region=None), session=session)
        await store.put("a", b"1")
        await store.put("b", b"2")
        await store.close()
        await store.close()

        session.client.assert_called_once_with("s3", region_name=None, endpoint_url=None)
        self.assertEqual(ctx.__aexit__.await_count, 1)

    async def test_explicit_credentials_are_forwarded_only_when_set(self) -> None:
        from unittest.mock import AsyncMock, MagicMock

        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=StubS3Client())
        ctx.__aexit__ = AsyncMock(return_value=False)
        session = MagicMock()
        session.client = MagicMock(return_value=ctx)

        config = S3Config(bucket="b", access_key_id="AK", secret_access_key="SK")
        store = S3Store(config, session=session)
        await store.put("a", b"1")

        session.client.assert_called_once_with(
            "s3",
            region_name="us-east-1",
            endpoint_url=None,
            aws_access_key_id="AK",
            aws_secret_access_key="SK",
        )
