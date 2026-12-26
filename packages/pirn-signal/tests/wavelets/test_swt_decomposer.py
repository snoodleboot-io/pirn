"""Unit tests for :class:`SWTDecomposer`."""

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
from pirn_signal.wavelets.swt_decomposer import SWTDecomposer
from tests.conftest import emit_signal_payload


class TestValidation(unittest.IsolatedAsyncioTestCase):
    def _make_bare_knot(self) -> SWTDecomposer:
        with Tapestry():
            k = SWTDecomposer.__new__(SWTDecomposer)
            object.__setattr__(k, "_config", KnotConfig(id="x"))
        return k

    async def test_rejects_empty_wavelet(self) -> None:
        k = self._make_bare_knot()
        with self.assertRaises((TypeError, ValueError)):
            await k.process(signal=None, wavelet="", level=3)  # pyright: ignore[reportArgumentType]  # empty wavelet name on purpose: exercises the non-empty check

    async def test_rejects_non_positive_level(self) -> None:
        k = self._make_bare_knot()
        with self.assertRaises((TypeError, ValueError)):
            await k.process(signal=None, wavelet="db4", level=0)  # pyright: ignore[reportArgumentType]  # zero value on purpose: exercises the positive-value check


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_emits_wavelet_payload(self) -> None:
        with Tapestry() as t:
            sig = emit_signal_payload(_config=KnotConfig(id="sig"))
            SWTDecomposer(signal=sig, wavelet="db4", level=5, _config=KnotConfig(id="s"))
        result = await t.run(RunRequest())
        out = result.outputs["s"]
        assert isinstance(out, WaveletPayload)
        assert out.metadata.wavelet_name == "db4"
        # pywt.swt with level=5 returns 5 (cA, cD) pairs → flattened to 10 arrays
        assert out.metadata.scale_count == 10
        assert out.metadata.signal_id == "test"
