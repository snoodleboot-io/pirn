"""``ValueCodec`` and the native ``DataStore`` formats (PIR-885).

Arrays and frames are written as ``.npy`` / Arrow IPC instead of pickle.  The
property that matters is exactness: a value read back must equal the original
in values, dtype, shape, index and column dtypes — and hash the same, since a
replay serves it in the original's place and the next knot's input hash must
still match the recording.
"""

from __future__ import annotations

import pickle
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from pirn.backends.base.value_codec import ValueCodec
from pirn.backends.local_disk_data_store import LocalDiskDataStore
from pirn.backends.signer import Signer
from pirn.core.content_hasher import ContentHasher
from pirn.core.optional_dependency import OptionalDependency
from pirn.core.transport.serializers.serialiser_error import SerialiserError
from pirn.exceptions.data_integrity_error import DataIntegrityError

_magic = b"PIRNV\x01"


def _round_trip(value: Any) -> tuple[bytes, Any]:
    codec = ValueCodec()
    payload = codec.encode(value)
    return payload, ValueCodec().decode(payload)


# ----------------------------------------------------------------- numpy


@pytest.mark.parametrize(
    "array",
    [
        np.arange(24, dtype=np.float64).reshape(2, 3, 4),
        np.asfortranarray(np.arange(12, dtype=np.int32).reshape(3, 4)),
        np.array([1, -2, 3], dtype=np.int8),
        np.array([True, False]),
        np.array(["2024-01-01", "NaT"], dtype="datetime64[ns]"),
        np.array([(1, 2.5)], dtype=[("a", "<i4"), ("b", "<f8")]),
        np.array(3.5),
        np.empty((0, 5), dtype=np.float32),
        np.array(["a", "bcd"]),
    ],
    ids=["f64-3d", "fortran", "int8", "bool", "datetime", "structured", "0-d", "empty", "unicode"],
)
def test_numpy_arrays_round_trip_natively_and_exactly(array: np.ndarray) -> None:
    # Act
    payload, restored = _round_trip(array)

    # Assert
    assert payload.startswith(_magic)
    assert type(restored) is np.ndarray
    assert restored.dtype == array.dtype
    assert restored.shape == array.shape
    assert restored.flags.f_contiguous == array.flags.f_contiguous
    np.testing.assert_array_equal(restored, array)
    assert ContentHasher.hash(restored) == ContentHasher.hash(array)


def test_an_object_array_falls_back_to_pickle() -> None:
    # Arrange
    array = np.array([1, "two", None], dtype=object)

    # Act
    payload, restored = _round_trip(array)

    # Assert
    assert not payload.startswith(_magic)
    assert restored.dtype == object
    assert list(restored) == [1, "two", None]


def test_an_ndarray_subclass_falls_back_to_pickle_and_keeps_its_type() -> None:
    # Arrange
    matrix = np.ma.masked_array([1.0, 2.0, 3.0], mask=[False, True, False])

    # Act
    payload, restored = _round_trip(matrix)

    # Assert
    assert not payload.startswith(_magic)
    assert type(restored) is np.ma.MaskedArray
    assert list(restored.mask) == [False, True, False]


# ----------------------------------------------------------------- pandas


def _frames() -> dict[str, Any]:
    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    return {
        "range-index": pd.DataFrame({"a": np.arange(5, dtype=np.float64), "b": np.arange(5)}),
        "named-int-index": pd.DataFrame(
            {"v": [1.5, 2.5]}, index=pd.Index([10, 20], name="key", dtype="int32")
        ),
        "tz-datetime-index": pd.DataFrame(
            {"v": [1, 2, 3]},
            index=pd.DatetimeIndex(
                ["2024-01-01 00:00", "2024-01-01 05:00", "2024-03-01"], tz="Europe/Oslo"
            ),
        ),
        # Arrow drops a DatetimeIndex's ``freq``: verified, refused, pickled.
        "freq-index": pd.DataFrame(
            {"v": [1, 2, 3]}, index=pd.date_range("2024-01-01", periods=3, freq="h")
        ),
        "categorical": pd.DataFrame({"c": pd.Categorical(["x", "y", "x"], ordered=True)}),
        "nullable": pd.DataFrame(
            {"i": pd.array([1, None, 3], dtype="Int64"), "s": pd.array(["a", None, "c"])}
        ),
        "multi-index": pd.DataFrame(
            {"v": [1.0, 2.0]},
            index=pd.MultiIndex.from_tuples([("a", 1), ("b", 2)], names=["k", "n"]),
        ),
        "timedelta": pd.DataFrame({"t": pd.to_timedelta([1, 2], unit="s")}),
    }


@pytest.mark.parametrize(
    "name",
    [
        "range-index",
        "named-int-index",
        "tz-datetime-index",
        "freq-index",
        "categorical",
        "nullable",
        "multi-index",
        "timedelta",
    ],
)
def test_pandas_frames_round_trip_exactly(name: str) -> None:
    # Arrange
    pd = pytest.importorskip("pandas")
    frame = _frames()[name]

    # Act
    payload, restored = _round_trip(frame)

    # Assert — exact, and native unless Arrow would drop something.
    pd.testing.assert_frame_equal(restored, frame, check_exact=True)
    assert type(restored.index) is type(frame.index)
    assert list(restored.dtypes) == list(frame.dtypes)
    assert ContentHasher.hash(restored) == ContentHasher.hash(frame)
    if name != "freq-index":
        assert payload.startswith(_magic)
    if name == "freq-index":
        assert not payload.startswith(_magic)
        assert restored.index.freq == frame.index.freq


def test_a_pandas_frame_arrow_cannot_carry_falls_back_to_pickle() -> None:
    # Arrange — integer column labels and a mixed object column.
    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    labels = pd.DataFrame({0: [1.0], 1: [2.0]})
    mixed = pd.DataFrame({"m": pd.array([1, "a"], dtype=object)})

    # Act / Assert
    for frame in (labels, mixed):
        payload, restored = _round_trip(frame)
        assert not payload.startswith(_magic)
        pd.testing.assert_frame_equal(restored, frame, check_exact=True)


# ----------------------------------------------------------------- arrow / polars


def test_a_pandas_frame_without_pyarrow_installed_falls_back_to_pickle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange — pandas installed without the arrow extra, as pirn-ml[ml] does
    # (PIR-896): the native serialiser must refuse, not abort the run.
    pd = pytest.importorskip("pandas")
    real_require = OptionalDependency.require

    def require_without_pyarrow(module: str, *, extra: str, package: str = "pirn-core") -> Any:
        if module == "pyarrow":
            raise ImportError("No module named 'pyarrow'", name="pyarrow")
        return real_require(module, extra=extra, package=package)

    monkeypatch.setattr(OptionalDependency, "require", staticmethod(require_without_pyarrow))
    frame = pd.DataFrame({"a": [1, 2], "b": [0.5, 1.5]})

    # Act
    payload, restored = _round_trip(frame)

    # Assert
    assert not payload.startswith(_magic)
    pd.testing.assert_frame_equal(restored, frame)


def test_an_arrow_table_round_trips_natively_with_its_schema_metadata() -> None:
    # Arrange
    pa = pytest.importorskip("pyarrow")
    table = pa.table(
        {"a": pa.array([1, 2], type=pa.int16()), "b": pa.array(["x", None])},
    ).replace_schema_metadata({"origin": "test"})

    # Act
    payload, restored = _round_trip(table)

    # Assert
    assert payload.startswith(_magic)
    assert restored.equals(table, check_metadata=True)
    assert restored.schema == table.schema


def test_a_polars_frame_round_trips_natively() -> None:
    # Arrange
    pl = pytest.importorskip("polars")
    frame = pl.DataFrame(
        {
            "i": pl.Series([1, None, 3], dtype=pl.Int16),
            "s": ["a", "b", None],
            "c": pl.Series(["x", "y", "x"], dtype=pl.Categorical),
            "l": [[1, 2], [], None],
        }
    )

    # Act
    payload, restored = _round_trip(frame)

    # Assert
    assert payload.startswith(_magic)
    assert restored.schema == frame.schema
    assert restored.equals(frame)


# ----------------------------------------------------------------- envelope


def test_a_bare_cloudpickle_payload_still_decodes() -> None:
    # Arrange — what every store wrote before native formats existed.
    import cloudpickle

    legacy = cloudpickle.dumps({"k": [1, 2, 3]})

    # Act / Assert
    assert legacy[:1] == b"\x80"
    assert ValueCodec().decode(legacy) == {"k": [1, 2, 3]}


def test_a_native_header_naming_an_unknown_type_is_refused() -> None:
    # Arrange
    name = b"builtins.dict"
    payload = _magic + len(name).to_bytes(2, "big") + name + pickle.dumps({"x": 1})

    # Act / Assert — the header can never route to pickle.
    with pytest.raises(SerialiserError, match="no serialiser"):
        ValueCodec().decode(payload)


# ----------------------------------------------------------------- signing


@pytest.mark.parametrize("signed", [True, False], ids=["signed", "unsigned"])
async def test_local_disk_stores_arrays_natively_and_round_trips(
    tmp_path: Path, signed: bool
) -> None:
    # Arrange
    signer = Signer.test_signer() if signed else None
    store = LocalDiskDataStore(tmp_path, signer=signer, allow_unsigned=not signed)
    array = np.linspace(0.0, 1.0, 1_000).reshape(10, 100)

    # Act
    await store.put("sha256:" + "ab" * 32, array)
    restored = await store.get("sha256:" + "ab" * 32)

    # Assert
    raw = next(tmp_path.rglob("*.pkl")).read_bytes()
    body = raw[32:] if signed else raw
    assert body.startswith(_magic)
    np.testing.assert_array_equal(restored, array)
    assert restored.dtype == array.dtype


async def test_a_tampered_native_payload_fails_signature_verification(tmp_path: Path) -> None:
    # Arrange
    store = LocalDiskDataStore(tmp_path, signer=Signer.test_signer())
    await store.put("sha256:" + "cd" * 32, np.arange(100, dtype=np.int64))
    path = next(tmp_path.rglob("*.pkl"))
    raw = bytearray(path.read_bytes())
    raw[32 + len(_magic) + 3] ^= 0xFF  # inside the type-name header
    path.write_bytes(bytes(raw))

    # Act / Assert
    with pytest.raises(DataIntegrityError):
        await store.get("sha256:" + "cd" * 32)
