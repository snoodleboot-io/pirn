"""``RunOutputs`` — ``RunResult.outputs``: every ``Ok`` knot's value, read through the store."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any, ClassVar

from pydantic import GetCoreSchemaHandler
from pydantic_core import core_schema

from pirn.core.shape_guard import ShapeGuard
from pirn.exceptions.output_not_retained_error import OutputNotRetainedError

if TYPE_CHECKING:
    from pirn.backends.base.data_store import DataStore


class RunOutputs(Mapping[str, Any]):
    """A read-only mapping ``knot_id`` → output for every knot that ended ``Ok``.

    A run no longer keeps every value it produced until it ends (PIR-904).
    Once all of an intermediate knot's children have received its value and
    the value is in the run's ``DataStore``, the engine drops it; lineage keeps
    its ``output_hash``.  So this mapping holds some values and only the hashes
    of the others:

    * **held** — the run's requested terminals, and any value the store does
      not hold (``RECOMPUTE``, over ``max_value_bytes``), are kept live;
    * **by hash** — every other value is read from the store by its content
      hash when it is looked up (:meth:`DataStore.get_blocking`), and is not
      cached here, so reading an intermediate does not pin it in memory.

    The mapping API is unchanged: ``outputs[k]``, ``outputs.get(k)``, ``k in
    outputs``, iteration in report order, ``len``, equality with a ``dict``.
    Membership and iteration never read the store.  A read that cannot be
    served — the store evicted or never had the value, or this mapping was
    read back from a history and has no store attached — raises
    :class:`~pirn.exceptions.output_not_retained_error.OutputNotRetainedError`
    naming the knot and the hash.  It is not a ``KeyError``, so ``get`` does
    not turn a lost value into its default.

    Persisted, it is only ``{knot_id: output_hash}``: a ``RunHistory`` stores
    hashes, never values.  Attach a store to a read-back run with
    :meth:`reading_from` (or ``RunResult.reading_values_from``).
    """

    #: The single key of the persisted (JSON) form.
    _persisted_key: ClassVar[str] = "__pirn_output_hashes__"

    def __init__(
        self,
        *,
        hashes: Mapping[str, str | None] | None = None,
        held: Mapping[str, Any] | None = None,
        store: DataStore | None = None,
    ) -> None:
        """Build the mapping.

        Args:
            hashes: Each output's content hash, in report order.  A key
                without a hash (``None``) can only be served from ``held``.
            held: Values kept live.  Keys not in ``hashes`` follow them, in
                this mapping's order.
            store: Where a value that is not held is read from.
        """
        self._hashes: dict[str, str | None] = dict(hashes or {})
        self._held: dict[str, Any] = dict(held or {})
        for knot_id in self._held:
            self._hashes.setdefault(knot_id, None)
        self._store = store

    # ------------------------------------------------------------- mapping

    def __getitem__(self, knot_id: str) -> Any:
        if knot_id in self._held:
            return self._held[knot_id]
        if knot_id not in self._hashes:
            raise KeyError(knot_id)
        digest = self._hashes[knot_id]
        if digest is None:
            raise OutputNotRetainedError(
                knot_id=knot_id,
                content_hash=None,
                reason="it was recorded without a content hash and is not held",
            )
        if self._store is None:
            raise OutputNotRetainedError(
                knot_id=knot_id,
                content_hash=digest,
                reason=(
                    "this run result has no data store attached (it was read back "
                    "from a RunHistory, which keeps hashes, not values); call "
                    "RunResult.reading_values_from(store) or DataStore.get(output_hash)"
                ),
            )
        try:
            return self._store.get_blocking(digest)
        except KeyError as exc:
            raise OutputNotRetainedError(
                knot_id=knot_id,
                content_hash=digest,
                reason=(
                    f"{type(self._store).__name__} no longer holds it (evicted, scrubbed, "
                    f"or never stored: RECOMPUTE or over max_value_bytes): {exc}"
                ),
            ) from exc

    def __contains__(self, knot_id: object) -> bool:
        return knot_id in self._hashes

    def __iter__(self) -> Iterator[str]:
        return iter(self._hashes)

    def __len__(self) -> int:
        return len(self._hashes)

    def __repr__(self) -> str:
        parts = ", ".join(
            f"{knot_id!r}: {self._held[knot_id]!r}"
            if knot_id in self._held
            else f"{knot_id!r}: <in store {digest}>"
            for knot_id, digest in self._hashes.items()
        )
        return f"RunOutputs({{{parts}}})"

    # ------------------------------------------------------------- hashes

    def hash_of(self, knot_id: str) -> str | None:
        """The content hash of ``knot_id``'s output (its lineage ``output_hash``).

        Raises:
            KeyError: If ``knot_id`` has no output in this run.
        """
        return self._hashes[knot_id]

    @property
    def output_hashes(self) -> dict[str, str | None]:
        """Every output's content hash, in report order."""
        return dict(self._hashes)

    def is_held(self, knot_id: str) -> bool:
        """Whether ``knot_id``'s value is held live rather than read from the store."""
        return knot_id in self._held

    @property
    def store(self) -> DataStore | None:
        """The store values that are not held are read from, if any."""
        return self._store

    def reading_from(self, store: DataStore | None) -> RunOutputs:
        """This mapping with values that are not held read from ``store``."""
        return RunOutputs(hashes=self._hashes, held=self._held, store=store)

    def hashes_only(self) -> RunOutputs:
        """This mapping holding no values: every one is read from the store.

        A value with no content hash has nowhere else to come from, so it
        stays held.  ``InMemoryHistory`` keeps a recorded run in this form.
        """
        return RunOutputs(
            hashes=self._hashes,
            held={k: v for k, v in self._held.items() if self._hashes.get(k) is None},
            store=self._store,
        )

    # ------------------------------------------------------------- pydantic

    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type: Any, handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        """Validate from a ``RunOutputs``, its persisted form, or a plain mapping.

        Serialises to the persisted form ``{"__pirn_output_hashes__":
        {knot_id: output_hash}}`` — hashes only, in Python and JSON mode alike.
        """
        return core_schema.no_info_plain_validator_function(
            cls._validate,
            serialization=core_schema.plain_serializer_function_ser_schema(cls._persisted),
        )

    @classmethod
    def _validate(cls, value: object) -> RunOutputs:
        if isinstance(value, RunOutputs):
            return value
        if not ShapeGuard.is_mapping(value):
            raise ValueError(f"outputs must be a mapping, got {type(value).__name__}")
        persisted = value.get(cls._persisted_key) if len(value) == 1 else None
        if ShapeGuard.is_mapping(persisted):
            hashes: dict[str, str | None] = {}
            for knot_id, digest in persisted.items():
                if not isinstance(knot_id, str) or not (digest is None or isinstance(digest, str)):
                    raise ValueError("persisted outputs must map knot ids to hashes")
                hashes[knot_id] = digest
            return RunOutputs(hashes=hashes)
        held: dict[str, Any] = {}
        for knot_id, item in value.items():
            if not isinstance(knot_id, str):
                raise ValueError(f"output keys are knot ids, got {type(knot_id).__name__}")
            held[knot_id] = item
        return RunOutputs(held=held)

    @staticmethod
    def _persisted(outputs: RunOutputs) -> dict[str, dict[str, str | None]]:
        return {RunOutputs._persisted_key: outputs.output_hashes}
