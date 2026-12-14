"""``max_value_bytes`` on every ``DataStore`` backend (PIR-885).

A store with a size limit declines a value whose serialized form is larger:
``put`` returns ``False`` and writes nothing, so the engine can mark the value
recomputable.  The limit is declared on ``retention`` and validated up front.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import numpy as np
import pytest
from pydantic import ValidationError

from pirn.backends.azure_blob_data_store import AzureBlobDataStore
from pirn.backends.base.data_store import DataStore
from pirn.backends.base.value_retention import ValueRetention
from pirn.backends.gcs_data_store import GCSDataStore
from pirn.backends.in_memory.in_memory_data_store import InMemoryDataStore
from pirn.backends.local_disk_data_store import LocalDiskDataStore
from pirn.backends.s3_data_store import S3DataStore
from pirn.backends.signer import Signer
from pirn.backends.valkey.valkey_data_store import ValKeyDataStore

_small = np.zeros(10, dtype=np.float64)  # ~200 bytes as .npy
_large = np.zeros(10_000, dtype=np.float64)  # ~80 kB as .npy
_limit = 4_096


def _valkey(limit: int | None) -> ValKeyDataStore:
    stored: dict[str, bytes] = {}

    async def fake_set(key: str, value: bytes, **_: Any) -> None:
        stored[key] = value

    client = AsyncMock()
    client.set = fake_set
    client.get = AsyncMock(side_effect=lambda key: stored.get(key))
    client.exists = AsyncMock(side_effect=lambda keys: int(keys[0] in stored))
    return ValKeyDataStore(client=client, signer=Signer.test_signer(), max_value_bytes=limit)


def _backends(tmp_path: Path) -> dict[str, Callable[[int | None], DataStore]]:
    return {
        "in_memory": lambda limit: InMemoryDataStore(max_value_bytes=limit),
        "local_disk": lambda limit: LocalDiskDataStore(
            tmp_path, signer=Signer.test_signer(), max_value_bytes=limit
        ),
        "valkey": _valkey,
    }


@pytest.mark.parametrize("backend", ["in_memory", "local_disk", "valkey"])
async def test_a_value_over_the_limit_is_declined_and_one_under_it_is_stored(
    tmp_path: Path, backend: str
) -> None:
    # Arrange
    store = _backends(tmp_path)[backend](_limit)

    # Act
    small_stored = await store.put("sha256:" + "01" * 32, _small)
    large_stored = await store.put("sha256:" + "02" * 32, _large)

    # Assert
    assert (small_stored, large_stored) == (True, False)
    assert await store.has("sha256:" + "01" * 32)
    assert not await store.has("sha256:" + "02" * 32)
    np.testing.assert_array_equal(await store.get("sha256:" + "01" * 32), _small)
    assert store.retention.max_value_bytes == _limit


@pytest.mark.parametrize("backend", ["in_memory", "local_disk", "valkey"])
async def test_without_a_limit_every_value_is_stored(tmp_path: Path, backend: str) -> None:
    # Arrange
    store = _backends(tmp_path)[backend](None)

    # Act / Assert
    assert await store.put("sha256:" + "03" * 32, _large) is True
    assert store.retention.max_value_bytes is None


@pytest.mark.parametrize(
    "factory",
    [
        lambda limit: S3DataStore(bucket="b", allow_unsigned=True, max_value_bytes=limit),
        lambda limit: GCSDataStore(bucket="b", allow_unsigned=True, max_value_bytes=limit),
        lambda limit: AzureBlobDataStore(container="c", allow_unsigned=True, max_value_bytes=limit),
    ],
    ids=["s3", "gcs", "azure"],
)
async def test_cloud_stores_decline_oversize_values_before_any_network_call(
    factory: Callable[[int], DataStore],
) -> None:
    # Arrange — no client is configured: a write attempt would fail loudly.
    store = factory(_limit)

    # Act / Assert
    assert await store.put("sha256:" + "04" * 32, _large) is False
    assert store.retention.max_value_bytes == _limit


def test_the_in_memory_store_keeps_an_unmeasurable_value() -> None:
    # A lock cannot be serialized, so its size is unknowable; the in-memory
    # store holds live objects and keeps it rather than refusing it.
    import asyncio
    import threading

    store = InMemoryDataStore(max_value_bytes=10)
    lock = threading.Lock()

    assert asyncio.run(store.put("sha256:lock", lock)) is True
    assert asyncio.run(store.get("sha256:lock")) is lock


@pytest.mark.parametrize("bad", [0, -1])
def test_a_non_positive_limit_is_refused(tmp_path: Path, bad: int) -> None:
    with pytest.raises(ValidationError):
        InMemoryDataStore(max_value_bytes=bad)
    with pytest.raises(ValidationError):
        LocalDiskDataStore(tmp_path, allow_unsigned=True, max_value_bytes=bad)
    with pytest.raises(ValidationError):
        ValueRetention(max_value_bytes=bad)


def test_a_size_limit_does_not_make_a_store_count_bounded() -> None:
    assert not ValueRetention(max_value_bytes=1).is_bounded
