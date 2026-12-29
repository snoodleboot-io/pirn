"""C12 (PIR-872): transports verify a signature before anything is unpickled.

Each transport that keeps knot outputs outside the process — a directory, a
Valkey/Redis key, an object-store bucket — reads back bytes another party may
have written.  These tests attack each one through its storage and pin that:

* a tampered body, a swapped type or format tag, a payload moved to another
  key, an unsigned payload and a payload signed with another key are all
  refused with ``TransportIntegrityError``;
* the refusal happens *before* unpickling: the attacker's payload carries a
  ``__reduce__`` that records a side effect, and the record stays empty;
* ``allow_unsigned=True`` still reads, and logs the RCE warning;
* a signed round trip works for pickled and ``.npy`` values.
"""

from __future__ import annotations

import dataclasses
import gc
import logging
import os
import pickle
import stat
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest

from pirn.backends.signer import Signer
from pirn.connectors.transports.object_store_transport import ObjectStoreTransport
from pirn.connectors.transports.valkey_transport import ValkeyTransport
from pirn.core.transport.data_transport import DataTransport
from pirn.core.transport.filesystem_transport import FilesystemTransport
from pirn.core.transport.serialised_value import SerialisedValue
from pirn.core.transport.serializers.serializer_registry import SerializerRegistry
from pirn.core.transport.smart_transport import SmartTransport
from pirn.core.transport.transport_envelope import TransportEnvelope
from pirn.core.transport.transport_handle import TransportHandle
from pirn.core.transport.transport_integrity_error import TransportIntegrityError
from pirn.exceptions.data_integrity_error import DataIntegrityError

_unpickled: list[str] = []


def _record(tag: str) -> str:
    """Called by unpickling a ``_Detonator``: proof that ``pickle.loads`` ran."""
    _unpickled.append(tag)
    return tag


class _Detonator:
    """A value whose unpickling has an observable side effect."""

    def __reduce__(self) -> tuple[Callable[[str], str], tuple[str]]:
        return (_record, ("detonated",))


# ------------------------------------------------------------------ fakes


class _FakeValkeyClient:
    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}

    async def set(self, key: str, value: bytes, expiry: Any = None) -> bool:
        self.data[key] = value
        return True

    async def get(self, key: str) -> bytes | None:
        return self.data.get(key)

    async def exists(self, keys: list[str]) -> int:
        return sum(key in self.data for key in keys)

    async def delete(self, keys: list[str]) -> int:
        return sum(self.data.pop(key, None) is not None for key in keys)


class _FakeObjectStore:
    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}

    async def put(self, key: str, payload: bytes) -> None:
        self.data[key] = payload

    async def get(self, key: str) -> AsyncIterator[bytes]:
        payload = self.data[key]

        async def _chunks() -> AsyncIterator[bytes]:
            yield payload

        return _chunks()

    async def list(self, prefix: str = "") -> AsyncIterator[str]:
        keys = [key for key in self.data if key.startswith(prefix)]

        async def _keys() -> AsyncIterator[str]:
            for key in keys:
                yield key

        return _keys()

    async def delete(self, key: str) -> None:
        self.data.pop(key, None)


@dataclasses.dataclass
class _Rig:
    """A transport plus raw access to the storage behind it, as an attacker has."""

    transport: DataTransport
    read_raw: Callable[[str], bytes]
    write_raw: Callable[[str, bytes], None]


def _filesystem_rig(tmp_path: Path, **signing: Any) -> _Rig:
    transport = FilesystemTransport(base_dir=tmp_path, sweep_on_startup=False, **signing)
    return _Rig(
        transport=transport,
        read_raw=lambda key: Path(key).read_bytes(),
        write_raw=lambda key, payload: Path(key).write_bytes(payload),
    )


class _OfflineValkeyTransport(ValkeyTransport):
    """A ``ValkeyTransport`` whose connection is a dict, not a server."""

    def __init__(self, client: _FakeValkeyClient, **signing: Any) -> None:
        super().__init__(host="localhost", **signing)
        self._fake = client

    async def _connect(self) -> Any:
        return self._fake


def _valkey_rig(tmp_path: Path, **signing: Any) -> _Rig:
    client = _FakeValkeyClient()
    return _Rig(
        transport=_OfflineValkeyTransport(client, **signing),
        read_raw=lambda key: client.data[key],
        write_raw=lambda key, payload: client.data.__setitem__(key, payload),
    )


def _object_store_rig(tmp_path: Path, **signing: Any) -> _Rig:
    store = _FakeObjectStore()
    transport = ObjectStoreTransport(store=store, **signing)  # pyright: ignore[reportArgumentType]  # fake stands in for an ObjectStore
    return _Rig(
        transport=transport,
        read_raw=lambda key: store.data[key],
        write_raw=lambda key, payload: store.data.__setitem__(key, payload),
    )


_rigs: dict[str, Callable[..., _Rig]] = {
    "filesystem": _filesystem_rig,
    "valkey": _valkey_rig,
    "object_store": _object_store_rig,
}


@pytest.fixture(params=sorted(_rigs))
def make_rig(request: pytest.FixtureRequest, tmp_path: Path) -> Callable[..., _Rig]:
    factory = _rigs[request.param]
    return lambda **signing: factory(tmp_path, **signing)


@pytest.fixture(autouse=True)
def _reset_record() -> None:
    _unpickled.clear()


def _signer() -> Signer:
    return Signer.test_signer()


def _forge(key: str, type_name: str, body: bytes, *, format_name: str = "pickle") -> bytes:
    """An unsigned frame, as an attacker without the key can build one."""
    envelope = TransportEnvelope("attacker", registry=SerializerRegistry(), signer=None)
    return envelope.seal(SerialisedValue(type_name, format_name, body), key=key)


async def _written(rig: _Rig, value: Any) -> TransportHandle:
    await rig.transport.begin_run("run")
    return await rig.transport.write("run", "knot", value)


async def _refused(read: Awaitable[Any], match: str) -> None:
    with pytest.raises(TransportIntegrityError, match=match):
        await read
    assert _unpickled == [], "the payload was unpickled before it was rejected"


# ------------------------------------------------------------------ round trip


async def test_signed_round_trip_of_a_pickled_value(make_rig: Callable[..., _Rig]) -> None:
    rig = make_rig(signer=_signer())
    handle = await _written(rig, {"score": 0.9, "ids": [1, 2]})
    assert await rig.transport.read(handle) == {"score": 0.9, "ids": [1, 2]}


async def test_signed_round_trip_of_native_and_refused_arrays(
    make_rig: Callable[..., _Rig],
) -> None:
    rig = make_rig(signer=_signer())
    plain = np.arange(12, dtype=np.float32).reshape(3, 4)
    objects = np.array([{"a": 1}, None], dtype=object)  # refused by .npy, so pickled
    plain_back = await rig.transport.read(await _written(rig, plain))
    objects_back = await rig.transport.read(await rig.transport.write("run", "o", objects))
    np.testing.assert_array_equal(plain_back, plain)
    assert plain_back.dtype == plain.dtype
    assert list(objects_back) == [{"a": 1}, None]


async def test_the_detonator_is_live_when_legitimately_signed(
    make_rig: Callable[..., _Rig],
) -> None:
    # Control for every "not unpickled" assertion below: the same payload,
    # signed with the right key, does run its side effect.
    rig = make_rig(signer=_signer())
    handle = await _written(rig, _Detonator())
    assert await rig.transport.read(handle) == "detonated"
    assert _unpickled == ["detonated"]


# ------------------------------------------------------------------ attacks


async def test_a_tampered_body_is_rejected(make_rig: Callable[..., _Rig]) -> None:
    rig = make_rig(signer=_signer())
    handle = await _written(rig, {"a": 1})
    stored = rig.read_raw(handle.key)
    rig.write_raw(handle.key, stored[:-1] + bytes([stored[-1] ^ 0x01]))
    await _refused(rig.transport.read(handle), "signature check failed")


async def test_a_body_replaced_with_a_signed_frames_header_is_rejected(
    make_rig: Callable[..., _Rig],
) -> None:
    # Keep the HMAC and frame header, swap in a malicious pickle as the body.
    rig = make_rig(signer=_signer())
    handle = await _written(rig, {"a": 1})
    stored = rig.read_raw(handle.key)
    legit_body = pickle.dumps({"a": 1}, protocol=5)
    header = stored[: len(stored) - len(legit_body)]
    rig.write_raw(handle.key, header + pickle.dumps(_Detonator(), protocol=5))
    await _refused(rig.transport.read(handle), "signature check failed")


async def test_a_swapped_type_tag_in_the_payload_is_rejected(
    make_rig: Callable[..., _Rig],
) -> None:
    rig = make_rig(signer=_signer())
    handle = await _written(rig, np.arange(4))
    stored = rig.read_raw(handle.key)
    # Steer the reader from .npy to pickle by rewriting the signed type and
    # format tags in place (same length, so the frame still parses).
    swapped = stored.replace(b"numpy.ndarray", b"pickle\x00\x00\x00\x00\x00\x00\x00")
    assert swapped != stored
    rig.write_raw(handle.key, swapped)
    await _refused(rig.transport.read(handle), "signature check failed")


async def test_a_handle_with_another_type_tag_is_rejected(
    make_rig: Callable[..., _Rig],
) -> None:
    rig = make_rig(signer=_signer())
    handle = await _written(rig, {"a": 1})
    lying = dataclasses.replace(handle, type_name="numpy.ndarray")
    await _refused(rig.transport.read(lying), "type tag mismatch")


async def test_a_signed_payload_moved_to_another_key_is_rejected(
    make_rig: Callable[..., _Rig],
) -> None:
    rig = make_rig(signer=_signer())
    first = await _written(rig, {"a": 1})
    second = await rig.transport.write("run", "other", {"b": 2})
    rig.write_raw(second.key, rig.read_raw(first.key))
    await _refused(rig.transport.read(second), "was written for key")


async def test_an_unsigned_payload_is_rejected_when_a_signer_is_set(
    make_rig: Callable[..., _Rig],
) -> None:
    rig = make_rig(signer=_signer())
    handle = await _written(rig, {"a": 1})
    forged = _forge(handle.key, handle.type_name, pickle.dumps(_Detonator(), protocol=5))
    rig.write_raw(handle.key, forged)
    await _refused(rig.transport.read(handle), "is unsigned")


async def test_a_bare_pickle_is_rejected_when_a_signer_is_set(
    make_rig: Callable[..., _Rig],
) -> None:
    rig = make_rig(signer=_signer())
    handle = await _written(rig, {"a": 1})
    rig.write_raw(handle.key, pickle.dumps(_Detonator(), protocol=5))
    await _refused(rig.transport.read(handle), "signature check failed")


async def test_a_payload_signed_with_another_key_is_rejected(
    make_rig: Callable[..., _Rig],
) -> None:
    rig = make_rig(signer=_signer())
    handle = await _written(rig, {"a": 1})
    other = TransportEnvelope("attacker", registry=SerializerRegistry(), signer=Signer(b"k" * 32))
    body = pickle.dumps(_Detonator(), protocol=5)
    payload = other.seal(SerialisedValue(handle.type_name, "pickle", body), key=handle.key)
    rig.write_raw(handle.key, payload)
    await _refused(rig.transport.read(handle), "signature check failed")


# ------------------------------------------------------------------ construction


def test_construction_without_a_signer_is_refused(make_rig: Callable[..., _Rig]) -> None:
    with pytest.raises(ValueError, match="remote-code-execution sink"):
        make_rig()


def test_allow_unsigned_without_the_environment_gate_is_refused(
    make_rig: Callable[..., _Rig], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PIRN_ALLOW_UNSIGNED", raising=False)
    with pytest.raises(ValueError, match="PIRN_ALLOW_UNSIGNED=1"):
        make_rig(allow_unsigned=True)


def test_a_signer_of_the_wrong_type_is_refused(make_rig: Callable[..., _Rig]) -> None:
    with pytest.raises(TypeError, match="signer must be a Signer"):
        make_rig(signer=b"not-a-signer")


async def test_allow_unsigned_reads_and_logs_the_rce_warning(
    make_rig: Callable[..., _Rig], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="pirn.backends.signing_requirement"):
        rig = make_rig(allow_unsigned=True)
    assert any(
        "allow_unsigned=True" in record.getMessage()
        and "remote-code-execution sink" in record.getMessage()
        for record in caplog.records
    )
    handle = await _written(rig, {"a": 1})
    assert await rig.transport.read(handle) == {"a": 1}


async def test_allow_unsigned_still_checks_the_type_tag(make_rig: Callable[..., _Rig]) -> None:
    rig = make_rig(allow_unsigned=True)
    handle = await _written(rig, {"a": 1})
    await _refused(
        rig.transport.read(dataclasses.replace(handle, type_name="builtins.list")),
        "type tag mismatch",
    )


# ------------------------------------------------------------------ private directory


async def test_the_private_default_round_trips_without_a_signer() -> None:
    transport = FilesystemTransport(sweep_on_startup=False)
    await transport.begin_run("run")
    handle = await transport.write("run", "k", {"a": 1})
    assert await transport.read(handle) == {"a": 1}
    await transport.end_run("run", success=True)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
async def test_the_private_default_directory_is_0700_and_owned_by_this_user() -> None:
    transport = FilesystemTransport(sweep_on_startup=False)
    await transport.begin_run("run")
    base_dir = transport.base_dir
    assert base_dir is not None
    info = os.stat(base_dir)
    assert stat.S_IMODE(info.st_mode) == 0o700
    assert info.st_uid == os.geteuid()
    await transport.end_run("run", success=True)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
async def test_a_private_directory_opened_to_others_is_refused() -> None:
    transport = FilesystemTransport(sweep_on_startup=False)
    await transport.begin_run("first")
    base_dir = transport.base_dir
    assert base_dir is not None
    os.chmod(base_dir, 0o777)
    with pytest.raises(TransportIntegrityError, match="no longer private"):
        await transport.begin_run("second")


async def test_the_private_directory_is_removed_with_the_transport() -> None:
    transport = FilesystemTransport(sweep_on_startup=False)
    await transport.begin_run("run")
    base_dir = transport.base_dir
    assert base_dir is not None and base_dir.is_dir()
    del transport
    gc.collect()
    assert not base_dir.exists()


async def test_the_private_default_verifies_when_given_a_signer() -> None:
    transport = FilesystemTransport(signer=_signer(), sweep_on_startup=False)
    await transport.begin_run("run")
    handle = await transport.write("run", "k", {"a": 1})
    Path(handle.key).write_bytes(pickle.dumps(_Detonator(), protocol=5))
    await _refused(transport.read(handle), "signature check failed")


def test_smart_transport_defaults_to_a_private_bulk_directory() -> None:
    smart = SmartTransport()
    bulk = smart._bulk  # pyright: ignore[reportPrivateUsage]  # the default bulk transport is what is pinned
    assert isinstance(bulk, FilesystemTransport)
    assert bulk.transport_id.startswith("filesystem:private-")


# ------------------------------------------------------------------ envelope


def test_a_malformed_frame_is_rejected_before_deserialising() -> None:
    envelope = TransportEnvelope("t", registry=SerializerRegistry(), signer=None)
    with pytest.raises(TransportIntegrityError, match="not a pirn transport frame"):
        envelope.open(pickle.dumps(_Detonator(), protocol=5), key="k", type_name="x")
    with pytest.raises(TransportIntegrityError, match="truncated frame header"):
        envelope.open(b"PIRNT\x01\x00\x05ab", key="k", type_name="x")
    assert _unpickled == []


def test_an_integrity_error_is_also_a_data_integrity_error() -> None:
    assert issubclass(TransportIntegrityError, DataIntegrityError)
    assert issubclass(TransportIntegrityError, ValueError)


def test_signing_requirement_does_not_warn_with_a_signer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with (
        patch.dict(os.environ, {"PIRN_ALLOW_UNSIGNED": "1"}),
        caplog.at_level(logging.WARNING, logger="pirn.backends.signing_requirement"),
    ):
        ValkeyTransport(host="localhost", signer=_signer(), allow_unsigned=True)
    assert caplog.records == []
