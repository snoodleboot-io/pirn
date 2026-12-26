"""``ClaimVerification`` — judge one claim against a memory store by relevance score.

Internal per-claim knot for
:class:`~pirn_agents.specializations.guardrails.fact_claim_verifier.FactClaimVerifier`'s
fan-out (PIR-867): each claim's search is independent of every other claim's,
so it is one node per claim rather than a hand-rolled ``for`` loop awaiting
``store.search`` directly.

A vector-backed store returns its nearest neighbours whenever it holds any
data, so "the search returned a hit" says nothing about support. The verdict is
therefore thresholded: the claim is supported only when the top hit's numeric
``"score"`` (larger is closer, as vector stores report it) is at least
``min_score``. The right threshold depends on the embedding model, so there is
no default.

Internal API.
"""

from __future__ import annotations

import math
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_agents.memory.stores.memory_store import MemoryStore
from pirn_agents.specializations.guardrails.claim_support import ClaimSupport


class ClaimVerification(Knot):
    """Search the memory store for one claim; supported iff the top hit scores >= ``min_score``.

    Zero hits means unsupported. A top hit without a numeric ``"score"`` raises
    :class:`ValueError`: the store carries no relevance score, so a thresholded
    verdict cannot be computed from it and none is guessed.
    """

    def __init__(
        self,
        *,
        claim: Knot | str,
        store: Knot | MemoryStore,
        min_score: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(claim=claim, store=store, min_score=min_score, _config=_config, **kwargs)

    async def process(
        self, claim: str, store: MemoryStore, min_score: float, **_: Any
    ) -> ClaimSupport:
        """Search ``store`` for ``claim`` and judge the top hit against ``min_score``.

        Args:
            claim: The claim to look up.
            store: The memory store searched.
            min_score: Minimum ``"score"`` the top hit needs for the claim to be
                supported. A finite number (not a bool).

        Returns:
            A :class:`ClaimSupport` whose ``data`` is the hits the search
            returned, so a downstream knot can cite them, and whose
            ``metadata.supported`` is the verdict. A bare ``bool`` would be
            core's ``Check`` role without ``Gate(check=)`` wiring (PIR-874).

        Raises:
            TypeError: If ``min_score`` is not a number.
            ValueError: If ``min_score`` is not finite, or the top hit has no
                numeric ``"score"``.
        """
        if isinstance(min_score, bool) or not isinstance(min_score, (int, float)):
            raise TypeError(
                f"ClaimVerification: min_score must be a number, got {type(min_score).__name__}"
            )
        if not math.isfinite(min_score):
            raise ValueError(f"ClaimVerification: min_score must be finite, got {min_score!r}")
        hits = await store.search(claim, top_k=1)
        if not hits:
            return ClaimSupport(claim, hits, supported=False)
        score = hits[0].get("score")
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            raise ValueError(
                "ClaimVerification: the store's hits carry no numeric 'score', so "
                "thresholded claim verification cannot use this store"
            )
        return ClaimSupport(claim, hits, supported=score >= min_score)
