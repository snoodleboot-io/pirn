"""Unit tests for :class:`ZstdCodec`. Skipped if ``zstandard`` is missing."""

from __future__ import annotations

import importlib.util
import unittest

if importlib.util.find_spec("zstandard") is None:
    raise unittest.SkipTest("zstandard not installed")

from pirn.connectors.file_formats.codecs.zstd_codec import ZstdCodec
from tests.unit.domains.connectors.file_formats.codecs._codec_round_trip import (
    CodecRoundTrip,
)


class TestZstdCodecConstruction(unittest.TestCase):
    def test_default_construction(self) -> None:
        codec = ZstdCodec()
        assert codec.name == "zstd"

    def test_level_must_be_int(self) -> None:
        with self.assertRaises(TypeError):
            ZstdCodec(level="3")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: constructor must reject it


class TestZstdCodecRoundTrip(unittest.IsolatedAsyncioTestCase):
    async def test_round_trip_bytes(self) -> None:
        payload = b"hello world " * 100
        await CodecRoundTrip.round_trip(ZstdCodec(), payload)

    async def test_compresses_smaller(self) -> None:
        payload = b"hello world " * 100
        compressed = await CodecRoundTrip.compress(ZstdCodec(), payload)
        assert len(compressed) < len(payload), (
            f"zstd should shrink repetitive input; got {len(compressed)} >= {len(payload)}"
        )

    async def test_empty_input(self) -> None:
        await CodecRoundTrip.round_trip(ZstdCodec(), b"")

    async def test_custom_level_round_trip(self) -> None:
        payload = b"abcdef" * 200
        await CodecRoundTrip.round_trip(ZstdCodec(level=1), payload)
