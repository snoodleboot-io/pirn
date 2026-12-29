"""``ValueSizer`` — an in-memory size estimate of a value without serialising it.

Two places need "how big is this value" on a hot path: ``SmartTransport``
routes small values inline and large ones to bulk storage, and
``InMemoryDataStore`` keeps its working set under a byte budget.  Both used to
answer by pickling or encoding the value — a full serialisation, and a
full-size copy, of every value, only to read its length.

This reads the size the value already knows where it can: ``nbytes`` of an
array or Arrow object, ``estimated_size()`` of a polars frame,
``memory_usage()`` of a pandas object, the length of a ``bytes`` or ``str``.
Builtin containers and plain objects are walked (iteratively, so depth is not
a problem) up to :attr:`_walk_budget` nodes, and a container cut short is
extrapolated from the share of it already seen.  It is an estimate — good
enough for routing and for a memory budget, never a serialised length.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Any, ClassVar

from pirn.core.shape_guard import ShapeGuard


class ValueSizer:
    """Stateless size estimates for routing and memory budgets."""

    #: Most nodes one estimate visits before extrapolating the rest.
    _walk_budget: ClassVar[int] = 10_000

    #: Libraries whose frames report their own size cheaply and eagerly.
    _eager_frame_libraries: ClassVar[frozenset[str]] = frozenset({"pandas", "polars"})

    @staticmethod
    def is_measurable(value: object) -> bool:
        """Whether :meth:`estimate` reads ``value``'s size rather than guessing it.

        True for scalars, buffers, strings, arrays and frames, and for builtin
        containers (whose walk reaches their leaves).  False for an arbitrary
        object, whose estimate is a walk of its ``__dict__`` that cannot see
        state held outside Python objects; a caller that needs a real size for
        such a value should serialise it.
        """
        if value is None or isinstance(
            value,
            (bytes, bytearray, memoryview, str, int, float, list, tuple, dict, set, frozenset),
        ):
            return True
        return ValueSizer._native_size(value) is not None

    @staticmethod
    def estimate(value: object) -> int:
        """Return an estimate of ``value``'s in-memory size, in bytes."""
        native = ValueSizer._native_size(value)
        if native is not None:
            return native
        total = 0
        budget = ValueSizer._walk_budget
        seen: set[int] = set()
        # Each entry is (object, weight): a container cut short by the budget
        # gives its sampled children a weight that stands for the unseen rest.
        stack: list[tuple[object, float]] = [(value, 1.0)]
        while stack and budget > 0:
            item, weight = stack.pop()
            if id(item) in seen:
                continue
            seen.add(id(item))
            budget -= 1
            native = ValueSizer._native_size(item)
            if native is not None:
                total += int(native * weight)
                continue
            total += int(ValueSizer._shallow_size(item) * weight)
            children = ValueSizer._children(item)
            if not children:
                continue
            sampled = children[:budget] if len(children) > budget else children
            child_weight = weight * len(children) / max(len(sampled), 1)
            stack.extend((child, child_weight) for child in sampled)
        return total

    @staticmethod
    def _shallow_size(item: object) -> int:
        """``sys.getsizeof``, or 0 for an object whose ``__sizeof__`` raises."""
        try:
            return sys.getsizeof(item)
        except Exception:
            # A library type with a broken or lazy ``__sizeof__``: it adds
            # nothing to the estimate rather than failing the store's ``put``.
            return 0

    @staticmethod
    def _children(item: object) -> list[object]:
        """The objects ``item`` holds that its own ``getsizeof`` does not count."""
        # Builtin dicts only: an arbitrary Mapping may compute its items (a
        # ``RunOutputs`` reads each one from a store), and sizing must not.
        if ShapeGuard.is_dict(item):
            pairs: list[object] = []
            for key, child in item.items():
                pairs.append(key)
                pairs.append(child)
            return pairs
        if isinstance(item, (list, tuple, set, frozenset)):
            return list(item)  # pyright: ignore[reportUnknownArgumentType]  # arbitrary container contents
        if isinstance(item, (str, bytes, int, float, bool, type)) or item is None:
            return []
        state = getattr(item, "__dict__", None)
        if isinstance(state, dict):
            return list(state.values())  # pyright: ignore[reportUnknownArgumentType, reportUnknownMemberType]  # arbitrary instance state
        return []

    @staticmethod
    def _native_size(value: object) -> int | None:
        """The size ``value`` reports itself, or ``None`` if it reports none."""
        if isinstance(value, (bytes, bytearray)):
            return len(value)
        if isinstance(value, memoryview):
            return value.nbytes
        if isinstance(value, str):
            return sys.getsizeof(value)
        if isinstance(value, (int, float, bool)) or value is None or isinstance(value, type):
            return None
        # Arrays, Arrow arrays/tables, torch tensors: ``nbytes`` is the buffer
        # size.  Looked up by name because none of them is a dependency here,
        # and guarded: a lazy collection (a dask DataFrame) raises rather than
        # compute it.
        try:
            nbytes = getattr(value, "nbytes", None)
        except Exception:
            nbytes = None
        if isinstance(nbytes, int) and not isinstance(nbytes, bool):
            return nbytes
        # Only an eager frame's size method is called: on a lazy one (dask)
        # ``memory_usage`` would compute the whole collection.
        if type(value).__module__.split(".", 1)[0] not in ValueSizer._eager_frame_libraries:
            return None
        for method_name in ("estimated_size", "memory_usage"):
            method = getattr(value, method_name, None)
            if callable(method):
                return ValueSizer._call_size(method)
        return None

    @staticmethod
    def _call_size(method: Callable[[], Any]) -> int | None:
        """Call a library's size method; a pandas frame returns a Series to sum."""
        try:
            reported = method()
        except Exception:
            # A same-named method of some other library with a different
            # signature: no native size, so the caller walks the object.
            return None
        if isinstance(reported, (int, float)) and not isinstance(reported, bool):
            return int(reported)
        total = getattr(reported, "sum", None)
        if callable(total):
            summed = total()
            if isinstance(summed, (int, float)):
                return int(summed)
            item = getattr(summed, "item", None)
            if callable(item):
                scalar = item()
                if isinstance(scalar, (int, float)):
                    return int(scalar)
        return None
