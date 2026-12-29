"""A knot that writes through a ``KeyedLineageStore`` from inside a run."""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot

from pirn_agents.memory.stores.keyed_lineage_store import KeyedLineageStore
from tests.memory.tapestry_reference_keyed_write import TapestryReferenceKeyedWrite


class KeyedPutKnot(Knot):
    """Writes one value directly and the same value through the old one-knot run."""

    async def process(
        self, direct: KeyedLineageStore, reference: KeyedLineageStore, **_: Any
    ) -> str:
        value = {"v": 1}
        identity = await direct.put(namespace="ns", key="k", value=value)
        await TapestryReferenceKeyedWrite.put(
            reference.history, reference.data_store, identity, value
        )
        return identity
