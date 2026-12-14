"""``SerializerRegistry`` — maps value types to the serialiser that handles them.

Concrete transports delegate type-aware serialisation here rather than
hard-coding type checks. The registry walks the MRO of a value's type
so subclasses inherit their parent's registration. Registrations are
ordered; the first match wins.

The :class:`~pirn.core.transport.serializers.pickle_serializer.PickleSerializer`
is the catch-all fallback that handles every type.

Two prebuilt registries:

* :meth:`SerializerRegistry.default` — numpy arrays as ``.npy`` when numpy is
  importable.  What the transports use.
* :meth:`SerializerRegistry.native` — ``default()`` plus Arrow IPC for
  ``pyarrow.Table``, ``polars.DataFrame`` and ``pandas.DataFrame``, each
  registered only once its library is loaded.  What the ``DataStore`` value
  codec uses (PIR-885).  It is kept separate because the pandas serialiser
  refuses, by raising, any frame that would not round-trip exactly; the codec
  falls back to pickle on that, and a transport has no such fallback.
"""

from __future__ import annotations

import sys

from pirn.core.transport.serializers.arrow_table_serializer import ArrowTableSerializer
from pirn.core.transport.serializers.pandas_frame_serializer import PandasFrameSerializer
from pirn.core.transport.serializers.pickle_serializer import PickleSerializer
from pirn.core.transport.serializers.polars_frame_serializer import PolarsFrameSerializer
from pirn.core.transport.serializers.serializer import Serializer


class SerializerRegistry:
    """Thread-safe (read-heavy) registry mapping types to serialisers.

    Usage
    -----
    >>> registry = SerializerRegistry.default()
    >>> ser = registry.get(my_value)
    >>> raw = ser.serialise(my_value)
    >>> original = ser.deserialise(raw, type(my_value).__qualname__)
    """

    def __init__(self) -> None:
        self._entries: list[tuple[type, Serializer]] = []

    def register(self, handled_type: type, serialiser: Serializer) -> None:
        """Register *serialiser* as the handler for *handled_type* and its subclasses.

        Registrations are prepended so later calls take priority over
        earlier ones (last-registered-wins for the same type).
        """
        self._entries.insert(0, (handled_type, serialiser))

    def get(self, value: object) -> Serializer:
        """Return the most specific registered serialiser for *value*.

        Falls back to :class:`~pirn.core.transport.serializers.pickle_serializer.PickleSerializer`
        if no registration matches.
        """
        value_type = type(value)
        for registered_type, serialiser in self._entries:
            if issubclass(value_type, registered_type) and serialiser.can_handle(value):
                return serialiser
        return PickleSerializer()

    def get_by_type_name(self, type_name: str) -> Serializer:
        """Return a serialiser capable of deserialising *type_name*.

        Iterates registrations in priority order and returns the first
        whose registered type's qualified name matches *type_name*.
        Falls back to :class:`~pirn.core.transport.serializers.pickle_serializer.PickleSerializer`.
        """
        for registered_type, serialiser in self._entries:
            qualified = f"{registered_type.__module__}.{registered_type.__qualname__}"
            if qualified == type_name or registered_type.__qualname__ == type_name:
                return serialiser
        return PickleSerializer()

    @classmethod
    def default(cls) -> SerializerRegistry:
        """Return a registry pre-populated with built-in serialisers.

        Optional serialisers are registered only when the corresponding
        library is importable, so callers do not need to install extras
        they do not use.
        """
        registry = cls()
        cls._register_numpy(registry)
        return registry

    @classmethod
    def native(cls) -> SerializerRegistry:
        """Return :meth:`default` plus the columnar serialisers for loaded libraries.

        ``pyarrow.Table``, ``polars.DataFrame`` and ``pandas.DataFrame`` each get
        an Arrow IPC serialiser — but only if that library is already in
        ``sys.modules``.  A value of one of those types cannot exist unless its
        library was imported, so nothing that could be serialised is missed,
        and building the registry never imports a dataframe library a pipeline
        does not use.  A caller that keeps a registry across calls rebuilds it
        when the set of loaded libraries grows (see ``ValueCodec``).
        """
        registry = cls.default()
        pyarrow = sys.modules.get("pyarrow")
        if pyarrow is not None:
            registry.register(pyarrow.Table, ArrowTableSerializer())
        polars = sys.modules.get("polars")
        if polars is not None:
            registry.register(polars.DataFrame, PolarsFrameSerializer())
        pandas = sys.modules.get("pandas")
        if pandas is not None:
            registry.register(pandas.DataFrame, PandasFrameSerializer())
        return registry

    @staticmethod
    def native_libraries() -> frozenset[str]:
        """The columnar libraries :meth:`native` would register right now."""
        return frozenset(name for name in ("pyarrow", "polars", "pandas") if name in sys.modules)

    @staticmethod
    def _register_numpy(registry: SerializerRegistry) -> None:
        try:
            import numpy as np

            from pirn.core.transport.serializers.numpy_serializer import NumpySerializer

            registry.register(np.ndarray, NumpySerializer())
        except ImportError:
            pass
