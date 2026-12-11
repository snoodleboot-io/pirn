"""Arrays and dataframes hash by dtype, shape and bytes, never by repr (PIR-884)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from pirn.core.array_digester import ArrayDigester
from pirn.core.content_hasher import ContentHasher


@pytest.fixture
def small_leaves(monkeypatch: pytest.MonkeyPatch) -> None:
    """Shrink the tree-digest leaf so small arrays exercise the multi-leaf paths."""
    monkeypatch.setattr(ArrayDigester, "_leaf_bytes", 64)


class TestNumpy:
    def test_an_array_is_no_longer_unhashable(self) -> None:
        assert "unhashable" not in ContentHasher.hash(np.arange(3))

    def test_different_values_hash_differently(self) -> None:
        assert ContentHasher.hash(np.arange(3)) != ContentHasher.hash(np.arange(1, 4))

    def test_dtype_is_part_of_the_identity(self) -> None:
        # Same bytes, different meaning.
        raw = np.arange(4, dtype=np.int32)
        assert ContentHasher.hash(raw) != ContentHasher.hash(raw.view(np.float32))

    def test_shape_is_part_of_the_identity(self) -> None:
        flat = np.arange(6)
        assert ContentHasher.hash(flat.reshape(2, 3)) != ContentHasher.hash(flat.reshape(3, 2))

    def test_byte_order_is_part_of_the_identity(self) -> None:
        little = np.arange(3, dtype="<i4")
        assert ContentHasher.hash(little) != ContentHasher.hash(little.astype(">i4"))

    @pytest.mark.usefixtures("small_leaves")
    @pytest.mark.parametrize(
        "layout",
        [
            np.asfortranarray,
            lambda a: a.T.copy().T,
            lambda a: np.ascontiguousarray(a),
        ],
    )
    def test_memory_layout_does_not_change_the_hash(self, layout: Any) -> None:
        # Arrange — several leaves, so the strided path splits leaves mid-row.
        array = np.arange(7 * 11, dtype=np.float64).reshape(7, 11)

        # Act
        relaid = layout(array)

        # Assert
        np.testing.assert_array_equal(relaid, array)
        assert ContentHasher.hash(relaid) == ContentHasher.hash(array)

    @pytest.mark.usefixtures("small_leaves")
    def test_a_strided_view_hashes_like_its_contiguous_copy(self) -> None:
        base = np.arange(400, dtype=np.int64).reshape(20, 20)
        view = base[::3, 1::2]

        assert not view.flags.c_contiguous
        assert ContentHasher.hash(view) == ContentHasher.hash(view.copy())

    @pytest.mark.usefixtures("small_leaves")
    def test_multi_leaf_digest_matches_a_single_threaded_reference(self) -> None:
        # Arrange
        array = np.arange(1000, dtype=np.uint8)
        flat = array.tobytes()
        import hashlib

        leaves = [hashlib.sha256(flat[i : i + 64]).digest() for i in range(0, len(flat), 64)]

        # Act / Assert
        assert ArrayDigester.digest(array) == hashlib.sha256(b"".join(leaves)).hexdigest()

    def test_empty_arrays_of_any_layout_hash_alike(self) -> None:
        empty = np.empty((0, 3))
        assert ContentHasher.hash(empty) == ContentHasher.hash(np.asfortranarray(empty))

    def test_object_arrays_hash_by_element(self) -> None:
        first = np.array(["a", 1, None], dtype=object)
        second = np.array(["a", 2, None], dtype=object)

        assert "unhashable" not in ContentHasher.hash(first)
        assert ContentHasher.hash(first) != ContentHasher.hash(second)
        assert ContentHasher.hash(first) == ContentHasher.hash(first.copy())

    def test_numpy_scalars_hash_by_value_and_dtype(self) -> None:
        assert ContentHasher.hash(np.int64(5)) == ContentHasher.hash(np.int64(5))
        assert ContentHasher.hash(np.int64(5)) != ContentHasher.hash(np.int32(5))

    def test_datetime_arrays_hash(self) -> None:
        stamps = np.array(["2024-01-01", "2024-01-02"], dtype="datetime64[ns]")
        assert ContentHasher.hash(stamps) != ContentHasher.hash(stamps + np.timedelta64(1, "ns"))

    def test_masked_arrays_include_their_mask(self) -> None:
        data = np.arange(3.0)
        first = np.ma.masked_array(data, mask=[False, True, False])
        second = np.ma.masked_array(data, mask=[False, False, False])

        assert ContentHasher.hash(first) != ContentHasher.hash(second)


class TestPandas:
    def test_frames_hash_by_content(self) -> None:
        first = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
        assert ContentHasher.hash(first) == ContentHasher.hash(first.copy())
        assert ContentHasher.hash(first) != ContentHasher.hash(first.assign(a=[1, 3]))

    def test_column_labels_and_index_are_part_of_the_identity(self) -> None:
        frame = pd.DataFrame({"a": [1, 2]})
        assert ContentHasher.hash(frame) != ContentHasher.hash(frame.rename(columns={"a": "b"}))
        assert ContentHasher.hash(frame) != ContentHasher.hash(frame.set_axis([5, 6]))

    def test_series_and_index_hash(self) -> None:
        series = pd.Series([1.0, 2.0], name="s")
        assert ContentHasher.hash(series) != ContentHasher.hash(series.rename("t"))
        assert ContentHasher.hash(pd.Index([1, 2])) != ContentHasher.hash(pd.Index([1, 3]))


class TestArrow:
    def test_tables_hash_by_content(self) -> None:
        table = pa.table({"a": [1, 2, 3], "b": ["x", None, "z"]})
        assert ContentHasher.hash(table) == ContentHasher.hash(pa.table(table.to_pydict()))
        assert ContentHasher.hash(table) != ContentHasher.hash(
            pa.table({"a": [1, 2, 4], "b": ["x", None, "z"]})
        )

    def test_chunking_does_not_change_the_hash(self) -> None:
        whole = pa.chunked_array([[1, 2, 3, 4]])
        split = pa.chunked_array([[1, 2], [3, 4]])
        assert ContentHasher.hash(whole) == ContentHasher.hash(split)

    def test_nulls_are_part_of_the_identity(self) -> None:
        assert ContentHasher.hash(pa.array([1, None])) != ContentHasher.hash(pa.array([1, 0]))
