"""IdentityWeakMemo — a value remembered per live object, keyed by identity."""

from __future__ import annotations

import threading
import weakref
from functools import partial
from typing import Generic, TypeVar

K = TypeVar("K")
V = TypeVar("V")


class IdentityWeakMemo(Generic[K, V]):
    """Remember one value per live object, keyed by the object's identity.

    ``weakref.WeakKeyDictionary`` keys on ``__hash__``/``__eq__``, which is wrong
    for a value object such as a frozen pydantic model: two equal models would
    share an entry, and one holding an unhashable field cannot be a key at all.
    This keys on ``id()`` instead and holds the object only weakly, so an entry
    lives exactly as long as its object.

    An entry found under ``id(obj)`` is trusted only when its weak reference
    still resolves to ``obj``.  The reference's callback removes the entry when
    the object is deallocated, which CPython does before the address can be
    handed to a new object, so a dead predecessor's value is never served (the
    same reasoning as ``PirnOpaqueValue``'s identity registry, PIR-852).

    Objects that cannot be weakly referenced are simply not remembered.
    """

    def __init__(self) -> None:
        self._entries: dict[int, tuple[weakref.ref[K], V]] = {}
        self._lock = threading.Lock()

    def get(self, obj: K) -> V | None:
        """Return the value remembered for *obj*, or ``None`` if there is none."""
        entry = self._entries.get(id(obj))
        if entry is not None and entry[0]() is obj:
            return entry[1]
        return None

    def put(self, obj: K, value: V) -> None:
        """Remember *value* for *obj* until *obj* is deallocated."""
        key = id(obj)
        try:
            ref = weakref.ref(obj, partial(self._forget, key))
        except TypeError:
            return
        with self._lock:
            self._entries[key] = (ref, value)

    def __len__(self) -> int:
        return len(self._entries)

    def _forget(self, key: int, ref: weakref.ref[K]) -> None:
        """Weakref callback: drop the entry of a deallocated object.

        Removes only the entry holding this exact reference, so a reference
        replaced by a later ``put`` removes nothing.  Takes no lock: it may run
        inside a garbage collection triggered while the lock is held.
        """
        entry = self._entries.get(key)
        if entry is not None and entry[0] is ref:
            self._entries.pop(key, None)
