"""Unit tests for :class:`MultiresolutionAnalyzer`."""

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
from pirn_signal.wavelets.multiresolution_analyzer import (
    MultiresolutionAnalyzer,
)
from tests.conftest import emit_signal_payload


class TestValidation(unittest.IsolatedAsyncioTestCase):
    def _make_bare_knot(self) -> MultiresolutionAnalyzer:
        with Tapestry():
            k = MultiresolutionAnalyzer.__new__(MultiresolutionAnalyzer)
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
    async def test_emits_wavelet_payload(self) -> None:
        with Tapestry() as t:
            sig = emit_signal_payload(_config=KnotConfig(id="sig"))
            MultiresolutionAnalyzer(
                signal=sig,
                wavelet_name="sym4",
                level_count=3,
                _config=KnotConfig(id="w"),
            )
        result = await t.run(RunRequest())
        out = result.outputs["w"]
        assert isinstance(out, WaveletPayload)
        assert out.metadata.wavelet_name == "sym4"
        # pywt.wavedec with level=3 returns level+1=4 arrays: [cA3, cD3, cD2, cD1]
        assert out.metadata.scale_count == 4
        assert len(out.data) == 4
