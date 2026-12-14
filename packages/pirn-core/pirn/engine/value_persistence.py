"""``ValuePersistence`` — whether a knot's output goes into the ``DataStore``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pirn.core.value_retention_mode import ValueRetentionMode
from pirn.engine.run_value_hashes import RunValueHashes

if TYPE_CHECKING:
    from pirn.backends.base.data_store import DataStore
    from pirn.core.knot import Knot


class ValuePersistence:
    """The engine's one decision about keeping an output (PIR-885)."""

    @staticmethod
    async def persist(knot: Knot, content_hash: str, value: Any, data_store: DataStore) -> bool:
        """Put *value* into *data_store* unless its knot or the store says not to.

        A ``RECOMPUTE`` knot's output is not written — unless its hash is an
        identity token rather than a content hash: such a value could never be
        verified on recompute, so it is stored as if the knot were ``STORE``.
        A ``STORE`` output is written, and the store may still decline it as
        larger than its ``max_value_bytes``.

        Args:
            knot: The knot that produced *value*.
            content_hash: The output's content hash — its ``DataStore`` key.
            value: The output.
            data_store: The run's value store.

        Returns:
            ``True`` if the value is now in the store; ``False`` if it was
            withheld, which the engine records as the lineage row's "value not
            stored" marker.
        """
        if knot.config.value_retention is ValueRetentionMode.RECOMPUTE and (
            RunValueHashes.is_reproducible(content_hash)
        ):
            return False
        return await data_store.put(content_hash, value)
