"""pandas and Arrow data hash by content, never by repr (PIR-884).

Skipped where pandas or pyarrow is not installed: neither is a pirn-core
dependency, and the cross-domain suite installs the wheels without them.
"""

from __future__ import annotations

import pytest

from pirn.core.content_hasher import ContentHasher

pd = pytest.importorskip("pandas")
pa = pytest.importorskip("pyarrow")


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


class TestPandasExtensionDtypes:
    @pytest.mark.parametrize("dtype", ["Int64", "UInt64", "int64[pyarrow]"])
    def test_nullable_ints_past_two_to_the_53_stay_distinct(self, dtype: str) -> None:
        # A float64 cast would merge 2**53 and 2**53 + 1.
        first = pd.Series([2**53, None], dtype=dtype)
        second = pd.Series([2**53 + 1, None], dtype=dtype)

        assert ContentHasher.hash(first) != ContentHasher.hash(second)

    def test_a_null_differs_from_the_fill_value(self) -> None:
        with_null = pd.Series([1, None], dtype="Int64")
        with_zero = pd.Series([1, 0], dtype="Int64")

        assert ContentHasher.hash(with_null) != ContentHasher.hash(with_zero)

    def test_nullable_booleans_hash_by_content(self) -> None:
        first = pd.Series([True, None], dtype="boolean")
        second = pd.Series([False, None], dtype="boolean")

        assert "unhashable" not in ContentHasher.hash(first, strict=True)
        assert ContentHasher.hash(first) != ContentHasher.hash(second)

    def test_categories_and_their_order_are_part_of_the_identity(self) -> None:
        # Same codes, different categories; then same categories, other order.
        first = pd.Series(pd.Categorical(["a", "b"], categories=["a", "b"]))
        second = pd.Series(pd.Categorical(["x", "y"], categories=["x", "y"]))
        reordered = pd.Series(pd.Categorical(["a", "b"], categories=["b", "a"]))
        ordered = pd.Series(pd.Categorical(["a", "b"], categories=["a", "b"], ordered=True))

        hashes = {ContentHasher.hash(s) for s in (first, second, reordered, ordered)}
        assert len(hashes) == 4

    def test_the_columns_axis_name_is_part_of_the_identity(self) -> None:
        frame = pd.DataFrame({"a": [1]})
        named = frame.rename_axis(columns="features")

        assert ContentHasher.hash(frame) != ContentHasher.hash(named)


class TestArrowTypes:
    def test_a_table_and_a_record_batch_hash_differently(self) -> None:
        table = pa.table({"a": [1, 2]})
        batch = pa.RecordBatch.from_pydict({"a": [1, 2]})

        assert ContentHasher.hash(table) != ContentHasher.hash(batch)

    def test_a_chunked_array_and_an_array_hash_differently(self) -> None:
        assert ContentHasher.hash(pa.chunked_array([[1, 2]])) != ContentHasher.hash(
            pa.array([1, 2])
        )

    def test_the_nullable_flag_is_part_of_the_identity(self) -> None:
        nullable = pa.table({"a": [1]}, schema=pa.schema([pa.field("a", pa.int64(), True)]))
        required = pa.table({"a": [1]}, schema=pa.schema([pa.field("a", pa.int64(), False)]))

        assert ContentHasher.hash(nullable) != ContentHasher.hash(required)
