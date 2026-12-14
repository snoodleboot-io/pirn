"""Unit tests for :class:`NumpySerializer`."""

from __future__ import annotations

import unittest

import numpy as np

from pirn.core.transport.serializers.numpy_serializer import NumpySerializer
from pirn.core.transport.serializers.serialiser_error import SerialiserError


class TestNumpySerializer(unittest.TestCase):
    def setUp(self) -> None:
        self.ser = NumpySerializer()

    def test_can_handle_ndarray(self) -> None:
        assert self.ser.can_handle(np.array([1.0, 2.0]))

    def test_cannot_handle_plain_list(self) -> None:
        assert not self.ser.can_handle([1.0, 2.0])

    def test_round_trip_1d_float64(self) -> None:
        arr = np.array([1.0, 2.0, 3.0], dtype=np.float64)
        raw = self.ser.serialise(arr)
        result = self.ser.deserialise(raw, "numpy.ndarray")
        np.testing.assert_array_equal(result, arr)

    def test_round_trip_2d_int32(self) -> None:
        arr = np.arange(12, dtype=np.int32).reshape(3, 4)
        raw = self.ser.serialise(arr)
        result = self.ser.deserialise(raw, "numpy.ndarray")
        np.testing.assert_array_equal(result, arr)

    def test_preserves_dtype(self) -> None:
        arr = np.array([1.0], dtype=np.float32)
        result = self.ser.deserialise(self.ser.serialise(arr), "numpy.ndarray")
        assert result.dtype == np.float32

    def test_deserialise_corrupted_data_raises(self) -> None:
        with self.assertRaises(SerialiserError):
            self.ser.deserialise(b"not-numpy", "numpy.ndarray")


class TestNumpySerializerFormat(unittest.TestCase):
    """The single-copy writer and reader stay byte-compatible with ``.npy`` (PIR-885)."""

    def setUp(self) -> None:
        self.ser = NumpySerializer()
        self.arrays = {
            "c-order": np.arange(12, dtype=np.float64).reshape(3, 4),
            "f-order": np.asfortranarray(np.arange(12, dtype=np.int16).reshape(3, 4)),
            "strided-view": np.arange(20, dtype=np.int64)[::3],
            "datetime": np.array(["2024-01-01", "NaT"], dtype="datetime64[s]"),
            "structured": np.array([(1, 2.5)], dtype=[("a", "<i4"), ("b", "<f8")]),
            "0-d": np.array(7, dtype=np.uint8),
        }

    def test_output_matches_numpy_save_byte_for_byte(self) -> None:
        import io

        for name, array in self.arrays.items():
            with self.subTest(name=name):
                expected = io.BytesIO()
                np.save(expected, array, allow_pickle=False)
                self.assertEqual(self.ser.serialise(array), expected.getvalue())

    def test_reads_back_a_writable_equal_array_in_the_same_layout(self) -> None:
        for name, array in self.arrays.items():
            with self.subTest(name=name):
                restored = self.ser.deserialise(self.ser.serialise(array), "numpy.ndarray")
                np.testing.assert_array_equal(restored, array)
                self.assertEqual(restored.dtype, array.dtype)
                self.assertTrue(restored.flags.writeable)
                self.assertEqual(
                    restored.flags.f_contiguous and not restored.flags.c_contiguous,
                    array.flags.f_contiguous and not array.flags.c_contiguous,
                )

    def test_object_arrays_and_subclasses_are_left_to_pickle(self) -> None:
        self.assertFalse(self.ser.can_handle(np.array([1, None], dtype=object)))
        self.assertFalse(self.ser.can_handle(np.ma.masked_array([1.0])))
