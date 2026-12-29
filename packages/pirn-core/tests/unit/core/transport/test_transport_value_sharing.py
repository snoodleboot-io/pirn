"""Transports: one materialised copy per parent, sizes read not serialised (PIR-904)."""

from __future__ import annotations

import asyncio
import pickle
import threading
from pathlib import Path
from typing import Any
from unittest import mock

import numpy as np

from pirn.backends.signer import Signer
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.core.transport.filesystem_transport import FilesystemTransport
from pirn.core.transport.inline_transport import InlineTransport
from pirn.core.transport.smart_transport import SmartTransport
from pirn.tapestry import Tapestry

_received: list[int] = []


@KnotFactory.knot
async def _make(seed: int) -> Any:
    return np.full(1000, float(seed))


@KnotFactory.knot
async def _use(a: Any) -> float:
    _received.append(id(a))
    return float(a[0])


async def test_children_share_one_materialised_copy_of_a_parent(tmp_path: Path) -> None:
    _received.clear()
    transport = FilesystemTransport(base_dir=tmp_path, signer=Signer.test_signer())
    with Tapestry(transport=transport) as tapestry:
        made = _make(
            seed=Parameter("seed", int, _config=KnotConfig(id="p")), _config=KnotConfig(id="m")
        )
        for i in range(3):
            _use(a=made, _config=KnotConfig(id=f"u{i}"))
    with mock.patch.object(
        FilesystemTransport,
        "_read_blocking",
        autospec=True,
        side_effect=FilesystemTransport._read_blocking,  # pyright: ignore[reportPrivateUsage]  # the read count is what is pinned
    ) as read:
        result = await tapestry.run(RunRequest(parameters={"seed": 5}))
    assert result.succeeded
    assert [result.outputs[f"u{i}"] for i in range(3)] == [5.0, 5.0, 5.0]
    # One read for the array (shared by all three children), one for the parameter.
    assert read.call_count == 2
    assert len(set(_received)) == 1


async def test_filesystem_transport_io_runs_off_the_event_loop(tmp_path: Path) -> None:
    transport = FilesystemTransport(base_dir=tmp_path, signer=Signer.test_signer())
    loop_thread = threading.get_ident()
    threads: list[int] = []
    original = FilesystemTransport._write_blocking  # pyright: ignore[reportPrivateUsage]  # wrapped to observe its thread

    def spy(self: FilesystemTransport, run_id: str, knot_id: str, value: Any) -> Any:
        threads.append(threading.get_ident())
        return original(self, run_id, knot_id, value)

    with mock.patch.object(FilesystemTransport, "_write_blocking", spy):
        await transport.begin_run("r")
        handle = await transport.write("r", "k", [1, 2, 3])
        assert await transport.read(handle) == [1, 2, 3]
        await transport.end_run("r", success=True)
    assert threads and loop_thread not in threads
    await asyncio.sleep(0)


async def test_smart_transport_sizes_an_array_without_pickling_it(tmp_path: Path) -> None:
    transport = SmartTransport(
        fast=InlineTransport(),
        bulk=FilesystemTransport(base_dir=tmp_path, signer=Signer.test_signer()),
        threshold_bytes=4096,
    )
    await transport.begin_run("r")
    with mock.patch.object(pickle, "dumps", side_effect=AssertionError("pickled to size")):
        small = await transport.write("r", "small", np.zeros(10))
        big = await transport.write("r", "big", np.zeros(10_000))
        assert transport._probe_size([{"a": "x" * 100} for _ in range(100)]) > 4096  # pyright: ignore[reportPrivateUsage]  # the probe is what is pinned
    assert small.transport_id == InlineTransport().transport_id
    assert big.transport_id.startswith("filesystem:")
    await transport.end_run("r", success=True)


def test_value_sizer_never_computes_or_trips_over_a_lazy_collection() -> None:
    from pirn.core.value_sizer import ValueSizer

    class _Lazy:
        """Stands in for a dask DataFrame: size probes raise or would compute."""

        def __init__(self) -> None:
            self.graph = {"layer": [1, 2, 3]}

        @property
        def nbytes(self) -> int:
            raise NotImplementedError("nbytes is not implemented on DataFrame")

        def memory_usage(self) -> int:
            raise AssertionError("computed the collection")

    assert not ValueSizer.is_measurable(_Lazy())
    assert ValueSizer.estimate(_Lazy()) > 0


def test_value_sizer_never_reads_a_lazy_mapping() -> None:
    from pirn.core.run_outputs import RunOutputs
    from pirn.core.value_sizer import ValueSizer

    # No store attached: reading any value would raise.
    outputs = RunOutputs(hashes={"k": "sha256:abc"})
    assert ValueSizer.estimate({"outputs": outputs}) > 0
