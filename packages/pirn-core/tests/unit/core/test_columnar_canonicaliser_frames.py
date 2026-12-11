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
