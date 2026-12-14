"""``ColumnarCanonicaliser`` — canonical forms for numpy, pandas, polars and Arrow data.

:class:`~pirn.core.content_hasher.ContentHasher` hands every value it does not
otherwise recognise to :meth:`ColumnarCanonicaliser.canonical`. A numpy array or
scalar, a pandas ``DataFrame``/``Series``/``Index``, a polars
``DataFrame``/``Series`` and an Arrow ``Table``/``RecordBatch``/``Array``/
``ChunkedArray`` each get a defined, deterministic canonical form:

* **numpy** — ``{"__ndarray__": {"dtype", "shape", "sha256"}}``. ``dtype`` is the
  dtype's ``descr`` (byte order and field names included), ``shape`` the shape, and
  ``sha256`` the :class:`~pirn.core.array_digester.ArrayDigester` digest of the
  C-order bytes. Arrays whose buffers hold pointers (``object`` dtype, numpy 2
  ``StringDType``, structured dtypes with object fields) are canonicalised element
  by element instead, under ``"items"``. A masked array adds its mask.
* **pandas** — the column labels, each column's dtype and values, and the index.
  Values go through the numpy form when ``to_numpy()`` yields a fixed-width array,
  and element by element otherwise.
* **polars** and **Arrow** — each column's name, dtype and values. A column with
  no nulls and a fixed-width type goes through the numpy form; anything else
  (strings, nested types, a column with nulls) element by element.

The libraries are never imported here: a value can only be a numpy array if numpy
is already in ``sys.modules``, so the module is looked up there. ``pirn-core``
therefore gains no dependency and no import cost.

The element-by-element fallbacks recurse through the caller's ``recurse``
callback, so they follow the caller's mode — a leaf with no canonical form
(a ``Timestamp`` in a pandas object column, say) is handled exactly as the same
leaf anywhere else.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from types import ModuleType
from typing import Any

from pirn.core.array_digester import ArrayDigester


class ColumnarCanonicaliser:
    """Stateless canonical-form builder for array and dataframe values."""

    @staticmethod
    def canonical(value: object, recurse: Callable[[object], object]) -> object | None:
        """Return ``value``'s canonical form, or ``None`` if it is not array data.

        Args:
            value: Any value.
            recurse: Canonicalises a nested plain-Python value (an element of an
                ``object`` array, a column label) in the caller's mode.

        Returns:
            A JSON-encodable canonical form, or ``None`` when ``value`` is not a
            numpy, pandas, polars or Arrow value (the caller carries on with its
            own branches).
        """
        numpy = ColumnarCanonicaliser._loaded("numpy")
        if numpy is not None and isinstance(value, (numpy.ndarray, numpy.generic)):
            # The type joins the identity: an ``np.matrix`` is not the ndarray
            # holding its bytes, nor is a numpy scalar its 0-d array.
            return ColumnarCanonicaliser._ndarray(
                numpy, numpy.asanyarray(value), recurse, ColumnarCanonicaliser._type_tag(value)
            )
        pandas = ColumnarCanonicaliser._loaded("pandas")
        if pandas is not None:
            form = ColumnarCanonicaliser._pandas(pandas, value, recurse)
            if form is not None:
                return form
        polars = ColumnarCanonicaliser._loaded("polars")
        if polars is not None:
            form = ColumnarCanonicaliser._polars(polars, value, recurse)
            if form is not None:
                return form
        pyarrow = ColumnarCanonicaliser._loaded("pyarrow")
        if pyarrow is not None:
            return ColumnarCanonicaliser._arrow(pyarrow, value, recurse)
        return None

    @staticmethod
    def _type_tag(value: object) -> str:
        """``module.qualname`` of ``value``'s type."""
        value_type = type(value)
        return f"{value_type.__module__}.{value_type.__qualname__}"

    @staticmethod
    def _loaded(name: str) -> ModuleType | None:
        """The module ``name`` if something already imported it, else ``None``."""
        return sys.modules.get(name)

    # ------------------------------------------------------------------ numpy

    @staticmethod
    def _ndarray(
        numpy: ModuleType,
        array: Any,
        recurse: Callable[[object], object],
        type_tag: str = "numpy.ndarray",
    ) -> object:
        dtype = array.dtype
        shape = [int(extent) for extent in array.shape]
        body: dict[str, object]
        if dtype.hasobject or dtype.kind in ("O", "T"):
            # The buffer holds pointers, not values: canonicalise the elements.
            body = {"dtype": str(dtype), "shape": shape, "items": recurse(array.tolist())}
        else:
            body = {
                "dtype": str(dtype.descr),
                "shape": shape,
                # The base-class view: a subclass (matrix, masked array) may
                # override reshape or view in ways the digest cannot follow.
                "sha256": ArrayDigester.digest(numpy.asarray(array)),
            }
        if isinstance(array, numpy.ma.MaskedArray):
            body["mask"] = ArrayDigester.digest(numpy.ma.getmaskarray(array))
        body["type"] = type_tag
        return {"__ndarray__": body}

    @staticmethod
    def _values(
        numpy: ModuleType, values: Any, as_list: Any, recurse: Callable[[object], object]
    ) -> object:
        """Numpy form of a fixed-width column, element-wise form otherwise."""
        if values.dtype.hasobject or values.dtype.kind in ("O", "T"):
            return {"__items__": recurse(as_list())}
        return ColumnarCanonicaliser._ndarray(numpy, values, recurse)

    # ----------------------------------------------------------------- pandas

    @staticmethod
    def _pandas(
        pandas: ModuleType, value: object, recurse: Callable[[object], object]
    ) -> object | None:
        # ``DataFrame.attrs`` is deliberately left out: it is free-form
        # metadata that pandas propagates unpredictably through operations,
        # not part of the frame's data.
        if isinstance(value, pandas.DataFrame):
            frame: Any = value
            columns = [
                ColumnarCanonicaliser._pandas_values(pandas, frame.iloc[:, position], recurse)
                for position in range(frame.shape[1])
            ]
            return {
                "__pandas_frame__": {
                    # An Index form, so the columns-axis name is included.
                    "columns": ColumnarCanonicaliser._pandas_index(pandas, frame.columns, recurse),
                    "dtypes": [
                        ColumnarCanonicaliser._pandas_dtype(pandas, dtype, recurse)
                        for dtype in frame.dtypes
                    ],
                    "index": ColumnarCanonicaliser._pandas_index(pandas, frame.index, recurse),
                    "data": columns,
                }
            }
        if isinstance(value, pandas.Series):
            series: Any = value
            return {
                "__pandas_series__": {
                    "name": recurse(series.name),
                    "dtype": ColumnarCanonicaliser._pandas_dtype(pandas, series.dtype, recurse),
                    "index": ColumnarCanonicaliser._pandas_index(pandas, series.index, recurse),
                    "data": ColumnarCanonicaliser._pandas_values(pandas, series, recurse),
                }
            }
        if isinstance(value, pandas.Index):
            return ColumnarCanonicaliser._pandas_index(pandas, value, recurse)
        return None

    @staticmethod
    def _pandas_index(
        pandas: ModuleType, index: Any, recurse: Callable[[object], object]
    ) -> object:
        return {
            "__pandas_index__": {
                "type": ColumnarCanonicaliser._type_tag(index),
                "names": recurse(list(index.names)),
                "dtype": ColumnarCanonicaliser._pandas_dtype(pandas, index.dtype, recurse),
                "data": ColumnarCanonicaliser._pandas_values(pandas, index, recurse),
            }
        }

    @staticmethod
    def _pandas_dtype(
        pandas: ModuleType, dtype: Any, recurse: Callable[[object], object]
    ) -> object:
        """A dtype's identity; a categorical's includes its categories and order."""
        if isinstance(dtype, pandas.CategoricalDtype):
            return {
                "category": ColumnarCanonicaliser._pandas_index(pandas, dtype.categories, recurse),
                "ordered": bool(dtype.ordered),
            }
        return str(dtype)

    @staticmethod
    def _pandas_values(
        pandas: ModuleType, column: Any, recurse: Callable[[object], object]
    ) -> object:
        """A Series' or Index's values, never through a lossy cast.

        * numpy-backed: the numpy form of ``to_numpy()``.
        * categorical: the codes (the categories are in the dtype form).
        * nullable numeric or boolean (``Int64``, ``boolean``,
          ``int64[pyarrow]``, ...): the values cast to their own numpy dtype
          with nulls filled, plus the null mask. ``to_numpy()`` alone would
          widen an integer column with a null to float64 and merge ``2**53``
          with ``2**53 + 1``.
        * anything else: element by element.
        """
        numpy = ColumnarCanonicaliser._loaded("numpy")
        if numpy is None:  # pragma: no cover - pandas always imports numpy
            return {"__items__": recurse(column.tolist())}
        dtype = column.dtype
        if isinstance(dtype, numpy.dtype):
            return ColumnarCanonicaliser._values(numpy, column.to_numpy(), column.tolist, recurse)
        if isinstance(dtype, pandas.CategoricalDtype):
            codes = numpy.asarray(column.array.codes)
            return {"codes": ColumnarCanonicaliser._ndarray(numpy, codes, recurse)}
        # Extension dtypes expose their storage dtype, when they have one, here.
        storage: Any = getattr(dtype, "numpy_dtype", None)
        if isinstance(storage, numpy.dtype) and storage.kind in ("b", "i", "u", "f"):
            mask = numpy.asarray(column.isna(), dtype=bool)
            filled = column.to_numpy(dtype=storage, na_value=storage.type(0))
            return {
                "values": ColumnarCanonicaliser._ndarray(numpy, filled, recurse),
                "mask": ColumnarCanonicaliser._ndarray(numpy, mask, recurse),
            }
        return {"__items__": recurse(column.tolist())}

    # ----------------------------------------------------------------- polars

    @staticmethod
    def _polars(
        polars: ModuleType, value: object, recurse: Callable[[object], object]
    ) -> object | None:
        if isinstance(value, polars.DataFrame):
            frame: Any = value
            return {
                "__polars_frame__": [
                    ColumnarCanonicaliser._polars_series(polars, column, recurse)
                    for column in frame.get_columns()
                ]
            }
        if isinstance(value, polars.Series):
            return {
                "__polars_series__": ColumnarCanonicaliser._polars_series(polars, value, recurse)
            }
        return None

    @staticmethod
    def _polars_series(
        polars: ModuleType, series: Any, recurse: Callable[[object], object]
    ) -> object:
        numpy = ColumnarCanonicaliser._loaded("numpy")
        data: object
        dtype = series.dtype
        fixed_width = dtype.is_numeric() or dtype.is_temporal() or dtype == polars.Boolean
        if numpy is not None and series.null_count() == 0 and fixed_width:
            data = ColumnarCanonicaliser._values(numpy, series.to_numpy(), series.to_list, recurse)
        else:
            # Nulls would turn an integer column into floats on the way to
            # numpy; strings, temporals and nested types have no fixed width.
            data = {"__items__": recurse(series.to_list())}
        return [series.name, str(series.dtype), data]

    # ------------------------------------------------------------------ arrow

    @staticmethod
    def _arrow(
        pyarrow: ModuleType, value: object, recurse: Callable[[object], object]
    ) -> object | None:
        if isinstance(value, (pyarrow.Table, pyarrow.RecordBatch)):
            table: Any = value
            return {
                "__arrow_table__": {
                    "type": ColumnarCanonicaliser._type_tag(value),
                    "columns": [
                        [
                            field.name,
                            str(field.type),
                            bool(field.nullable),
                            ColumnarCanonicaliser._arrow_values(pyarrow, column, recurse),
                        ]
                        for field, column in zip(table.schema, table.columns, strict=True)
                    ],
                }
            }
        if isinstance(value, (pyarrow.Array, pyarrow.ChunkedArray)):
            array: Any = value
            chunked = isinstance(value, pyarrow.ChunkedArray)
            return {
                "__arrow_array__": [
                    "chunked" if chunked else "array",
                    str(array.type),
                    ColumnarCanonicaliser._arrow_values(pyarrow, array, recurse),
                ]
            }
        return None

    @staticmethod
    def _arrow_values(
        pyarrow: ModuleType, column: Any, recurse: Callable[[object], object]
    ) -> object:
        numpy = ColumnarCanonicaliser._loaded("numpy")
        kind = column.type
        types = pyarrow.types
        fixed_width = (
            types.is_integer(kind)
            or types.is_floating(kind)
            or types.is_boolean(kind)
            or types.is_temporal(kind)
        )
        if numpy is not None and fixed_width and column.null_count == 0:
            values = column.to_numpy(zero_copy_only=False)
            return ColumnarCanonicaliser._values(numpy, values, column.to_pylist, recurse)
        return {"__items__": recurse(column.to_pylist())}
