"""``PandasFrameSerializer`` — ``pandas.DataFrame`` values as Arrow IPC.

The frame is converted with ``pyarrow.Table.from_pandas``, which records the
index, the column labels and each column's pandas dtype in the schema's pandas
metadata, and written as an Arrow IPC stream.  Reading needs no unpickling.

The pandas-to-Arrow conversion is the one leg of this module that is not
exact for every frame: an object column holding mixed types, a non-string
column label, or a dtype Arrow has no mapping for either fails to convert or
comes back changed.  So the serialiser refuses what it can rule out cheaply
(:meth:`can_handle`), then proves the rest: :meth:`serialise` reads its own
bytes back and compares them with the original by pandas' strictest
equality check (values, dtypes, index and column types, ``freq``) plus
``attrs``, raising ``SerialiserError`` on any difference.  A caller
with a fallback — the ``DataStore`` value codec — then stores the frame with
pickle instead.  The check costs one Arrow decode and one ``DataFrame.equals``
per write, and is what lets a frame be stored natively without ever changing
what a replay serves.

Registered by :meth:`~pirn.core.transport.serializers.serializer_registry.SerializerRegistry.native`
when ``pandas`` is loaded.  Needs ``pyarrow`` (``pirn-core[arrow]``).
"""

from __future__ import annotations

from typing import Any

from pirn.core.optional_dependency import OptionalDependency
from pirn.core.transport.serializers.arrow_table_serializer import ArrowTableSerializer
from pirn.core.transport.serializers.serialiser_error import SerialiserError
from pirn.core.transport.serializers.serializer import Serializer


class PandasFrameSerializer(Serializer):
    """Serialise a ``pandas.DataFrame`` as an Arrow IPC stream, verified exact."""

    def __init__(self) -> None:
        self._arrow = ArrowTableSerializer()

    def serialise(self, value: Any) -> bytes:
        pa = OptionalDependency.require("pyarrow", extra="arrow")
        try:
            table = pa.Table.from_pandas(value)
        except Exception as exc:
            raise SerialiserError(
                f"PandasFrameSerializer: cannot convert frame to Arrow: {exc}"
            ) from exc
        payload = self._arrow.serialise(table)
        restored = self.deserialise(payload, "pandas.DataFrame")
        if not PandasFrameSerializer._identical(value, restored):
            raise SerialiserError(
                "PandasFrameSerializer: the frame does not round-trip through Arrow exactly "
                "(a dtype, index or column label would change)"
            )
        return payload

    def deserialise(self, data: bytes, type_name: str) -> Any:
        return self.deserialise_buffer(memoryview(data), type_name)

    def deserialise_buffer(self, data: memoryview, type_name: str) -> Any:
        table = self._arrow.deserialise_buffer(data, type_name)
        try:
            return table.to_pandas()
        except Exception as exc:
            raise SerialiserError(
                f"PandasFrameSerializer: cannot convert Arrow table to a frame: {exc}"
            ) from exc

    def can_handle(self, value: Any) -> bool:
        """Accept a plain ``DataFrame`` whose labels and dtypes Arrow can carry.

        Refused, and so pickled: a subclass, a frame with non-string or
        duplicate column labels or a column ``MultiIndex``, and a frame with an
        ``object`` column — Arrow infers a type for those from the values, and
        either fails or changes the dtype.  Refused too when pyarrow is not
        installed (pandas without the ``arrow`` extra), so the frame is pickled
        instead of failing the run (PIR-896).
        """
        try:
            pd = OptionalDependency.require("pandas", extra="data", package="pirn-data")
            OptionalDependency.require("pyarrow", extra="arrow")
        except ImportError:
            return False
        if type(value) is not pd.DataFrame:
            return False
        columns = value.columns
        if columns.nlevels != 1 or not columns.is_unique:
            return False
        if not all(isinstance(label, str) for label in columns):
            return False
        import numpy as np

        return not any(isinstance(dtype, np.dtype) and dtype.hasobject for dtype in value.dtypes)

    @staticmethod
    def _identical(original: Any, restored: Any) -> bool:
        """True if *restored* is *original* exactly, by pandas' own strictest check.

        ``pandas.testing.assert_frame_equal`` with exact values compares the
        index and column types, names and dtypes, every column's dtype
        (categories and their order included), a ``DatetimeIndex``'s ``freq``
        and the frame's flags — each a thing Arrow can drop on the way back.
        ``attrs`` it does not compare, so that is checked alongside.
        """
        testing = OptionalDependency.require("pandas.testing", extra="data", package="pirn-data")
        try:
            testing.assert_frame_equal(
                restored, original, check_exact=True, check_freq=True, check_flags=True
            )
        except AssertionError:
            return False
        return bool(restored.attrs == original.attrs)
