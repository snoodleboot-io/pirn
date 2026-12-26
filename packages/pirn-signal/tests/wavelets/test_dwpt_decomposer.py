"""Unit tests for :class:`DWPTDecomposer`."""

from __future__ import annotations

import importlib.util
import unittest

if importlib.util.find_spec("scipy") is None:
    raise unittest.SkipTest("scipy not installed")

if importlib.util.find_spec("pywt") is None:
    raise unittest.SkipTest("pywt not installed")

from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_signal.types.wavelet_payload import WaveletPayload
from pirn_signal.wavelets.dwpt_decomposer import DWPTDecomposer
from tests.conftest import emit_signal_payload


class TestValidation(unittest.IsolatedAsyncioTestCase):
    def _make_bare_knot(self) -> DWPTDecomposer:
        with Tapestry():
            k = DWPTDecomposer.__new__(DWPTDecomposer)
            object.__setattr__(k, "_config", KnotConfig(id="x"))
        return k

    async def test_rejects_empty_wavelet_name(self) -> None:
        k = self._make_bare_knot()
        with self.assertRaises((TypeError, ValueError)):
            await k.process(signal=None, wavelet_name="", level_count=3)  # pyright: ignore[reportArgumentType]  # empty wavelet name on purpose: exercises the non-empty check

    async def test_rejects_non_positive_level_count(self) -> None:
        k = self._make_bare_knot()
        with self.assertRaises((TypeError, ValueError)):
            await k.process(signal=None, wavelet_name="db4", level_count=0)  # pyright: ignore[reportArgumentType]  # zero value on purpose: exercises the positive-value check


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_emits_wavelet_payload_with_packet_count(self) -> None:
        with Tapestry() as t:
            sig = emit_signal_payload(_config=KnotConfig(id="sig"))
            DWPTDecomposer(
                signal=sig,
                wavelet_name="db4",
                level_count=3,
                _config=KnotConfig(id="w"),
            )
        result = await t.run(RunRequest())
        out = result.outputs["w"]
        assert isinstance(out, WaveletPayload)
        assert out.metadata.wavelet_name == "db4"
        assert out.metadata.scale_count == 8
        assert len(out.data) == 8
