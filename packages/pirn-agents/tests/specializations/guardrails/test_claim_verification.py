"""Tests for :class:`ClaimVerification` (thresholded verdict, PIR-872)."""

from __future__ import annotations

import unittest
from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_agents.memory.stores.memory_store import MemoryStore
from pirn_agents.specializations.guardrails.claim_support import ClaimSupport
from pirn_agents.specializations.guardrails.claim_verification import ClaimVerification


class _Store(MemoryStore):
    def __init__(self, hits: Sequence[Mapping[str, Any]]) -> None:
        self._hits = hits

    async def store(self, key, value) -> None:
        pass

    async def retrieve(self, key) -> None:
        return None

    async def search(self, query, *, top_k=10) -> Sequence[Mapping[str, Any]]:
        return self._hits

    async def forget(self, key) -> None:
        pass

    async def close(self) -> None:
        pass


def _knot(hits: Sequence[Mapping[str, Any]]) -> ClaimVerification:
    with Tapestry():
        return ClaimVerification(
            claim="c", store=_Store(hits), min_score=0.5, _config=KnotConfig(id="cv")
        )


class TestClaimVerification(unittest.IsolatedAsyncioTestCase):
    async def _run(self, hits: Sequence[Mapping[str, Any]], min_score: Any = 0.5) -> ClaimSupport:
        with Tapestry() as t:
            ClaimVerification(
                claim="c", store=_Store(hits), min_score=min_score, _config=KnotConfig(id="cv")
            )
        result = await t.run(RunRequest())
        assert result.succeeded, result.exceptions
        return result.outputs["cv"]

    async def test_score_at_or_above_threshold_is_supported(self) -> None:
        out = await self._run([{"fact": "c", "score": 0.5}])
        assert isinstance(out, ClaimSupport)
        assert out.data == ({"fact": "c", "score": 0.5},)
        assert out.metadata.supported is True
        assert (await self._run([{"score": 0.9}])).metadata.supported is True

    async def test_score_below_threshold_is_unsupported(self) -> None:
        out = await self._run([{"fact": "c", "score": 0.49}])
        assert out.metadata.supported is False
        assert out.metadata.hit_count == 1
        assert out.data == ({"fact": "c", "score": 0.49},)

    async def test_no_hits_is_unsupported(self) -> None:
        out = await self._run([])
        assert out.metadata.supported is False
        assert out.data == ()


class TestProcessValidation(unittest.IsolatedAsyncioTestCase):
    async def test_hit_without_score_raises_value_error(self) -> None:
        knot = _knot([{"fact": "c"}])
        with self.assertRaisesRegex(ValueError, "no numeric 'score'"):
            await knot.process(claim="c", store=_Store([{"fact": "c"}]), min_score=0.5)

    async def test_non_numeric_score_raises_value_error(self) -> None:
        knot = _knot([])
        with self.assertRaisesRegex(ValueError, "no numeric 'score'"):
            await knot.process(claim="c", store=_Store([{"score": "high"}]), min_score=0.5)

    async def test_min_score_type_raises_type_error(self) -> None:
        knot = _knot([])
        for bad in ("0.5", None, True):
            with self.assertRaisesRegex(TypeError, "min_score"):
                await knot.process(claim="c", store=_Store([]), min_score=bad)

    async def test_non_finite_min_score_raises_value_error(self) -> None:
        knot = _knot([])
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaisesRegex(ValueError, "finite"):
                await knot.process(claim="c", store=_Store([]), min_score=bad)


if __name__ == "__main__":
    unittest.main()
