"""A ``Payload`` hashes by frame *and* data; its audit view stays the frame (PIR-884, PIR-886).

Before PIR-884 a payload hashed through its audit view, which is the frame alone,
so two payloads carrying different data under one frame hashed equal — and the
engine's ``DataStore``, keyed by that hash, served one in place of the other.
"""

from __future__ import annotations

import copy
import pickle
import threading
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pytest
from pydantic import BaseModel, PrivateAttr

from pirn.core.content_hasher import ContentHasher
from pirn.core.payload import Payload
from pirn.core.pirn_opaque_value import PirnOpaqueValue


@dataclass(frozen=True)
class _Frame(PirnOpaqueValue):
    """A frame whose audit view is a small summary, like every domain frame."""

    source: str
    length: int

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {"source": self.source, "length": self.length}


class _ArrayPayload(Payload[_Frame, Any]):
    """A payload carrying an arbitrary value under a ``_Frame``."""


class _OtherPayload(Payload[_Frame, Any]):
    """A second payload type, to show the type is part of the identity."""


@dataclass
class _Wrapper(PirnOpaqueValue):
    """A data wrapper whose audit view hides its array, like ``MLFeatures``."""

    matrix: np.ndarray

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {"rows": int(self.matrix.shape[0])}


def _frame() -> _Frame:
    return _Frame(source="s1", length=4)


class TestHashIdentity:
    def test_equal_frame_different_data_hashes_differently(self) -> None:
        # Arrange
        first = _ArrayPayload(_frame(), np.array([1.0, 2.0, 3.0, 4.0]))
        second = _ArrayPayload(_frame(), np.array([9.0, 9.0, 9.0, 9.0]))

        # Act / Assert
        assert ContentHasher.hash(first) != ContentHasher.hash(second)

    def test_equal_frame_equal_data_hashes_equal(self) -> None:
        # Arrange
        first = _ArrayPayload(_frame(), np.arange(10.0))
        second = _ArrayPayload(_frame(), np.arange(10.0))

        # Act / Assert
        assert ContentHasher.hash(first) == ContentHasher.hash(second)

    def test_different_frame_equal_data_hashes_differently(self) -> None:
        first = _ArrayPayload(_Frame(source="a", length=4), np.arange(4.0))
        second = _ArrayPayload(_Frame(source="b", length=4), np.arange(4.0))

        assert ContentHasher.hash(first) != ContentHasher.hash(second)

    def test_payload_type_is_part_of_the_identity(self) -> None:
        first = _ArrayPayload(_frame(), np.arange(4.0))
        second = _OtherPayload(_frame(), np.arange(4.0))

        assert ContentHasher.hash(first) != ContentHasher.hash(second)

    def test_data_wrapper_contributes_its_array_not_its_audit_summary(self) -> None:
        # Arrange — equal row counts, so the wrapper's audit views are equal.
        first = _ArrayPayload(_frame(), _Wrapper(np.zeros((3, 2))))
        second = _ArrayPayload(_frame(), _Wrapper(np.ones((3, 2))))

        # Act / Assert
        assert first.data._pirn_audit_dict() == second.data._pirn_audit_dict()
        assert ContentHasher.hash(first) != ContentHasher.hash(second)

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            ({"a": 1, "b": [1, 2]}, {"a": 1, "b": [1, 3]}),
            ((1, 2, 3), (1, 2, 4)),
            ([np.zeros(3), np.ones(3)], [np.zeros(3), np.zeros(3)]),
            ({"curve": np.arange(3)}, {"curve": np.arange(1, 4)}),
        ],
    )
    def test_plain_python_data_is_part_of_the_identity(self, left: Any, right: Any) -> None:
        assert ContentHasher.hash(_ArrayPayload(_frame(), left)) != ContentHasher.hash(
            _ArrayPayload(_frame(), right)
        )

    def test_nested_payload_contributes_its_own_data(self) -> None:
        inner_a = _ArrayPayload(_frame(), np.zeros(2))
        inner_b = _ArrayPayload(_frame(), np.ones(2))

        assert ContentHasher.hash(_ArrayPayload(_frame(), (inner_a,))) != ContentHasher.hash(
            _ArrayPayload(_frame(), (inner_b,))
        )


class TestAuditView:
    def test_audit_view_is_still_the_frame_alone(self) -> None:
        # Arrange — PR #401 persists audit views, so they must stay small.
        payload = _ArrayPayload(_frame(), np.zeros(1_000_000))

        # Act
        audit = payload._pirn_audit_dict()

        # Assert
        assert audit == {"source": "s1", "length": 4}


class TestDigestCache:
    def test_data_is_digested_once_per_instance(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Arrange
        calls: list[object] = []
        real = ContentHasher.content_digest

        def counting(value: Any) -> str:
            calls.append(value)
            return real(value)

        monkeypatch.setattr(ContentHasher, "content_digest", staticmethod(counting))
        payload = _ArrayPayload(_frame(), np.arange(100.0))

        # Act
        hashes = {ContentHasher.hash(payload) for _ in range(5)}

        # Assert
        assert len(hashes) == 1
        assert len(calls) == 1

    @pytest.mark.parametrize("duplicate", [copy.copy, copy.deepcopy])
    def test_a_copy_does_not_inherit_the_cached_digest(self, duplicate: Any) -> None:
        # Arrange — a copy mutated before it is ever hashed must not pass as
        # the original.
        original = _ArrayPayload(_frame(), np.arange(4.0))
        original_hash = ContentHasher.hash(original)
        clone = duplicate(original)
        clone.data[0] = 99.0

        # Act / Assert
        assert clone._data_digest is None
        if duplicate is copy.deepcopy:
            assert ContentHasher.hash(clone) != original_hash

    def test_pickle_round_trip_recomputes_an_equal_digest(self) -> None:
        # Arrange
        original = _ArrayPayload(_frame(), np.arange(4.0))
        original_hash = ContentHasher.hash(original)

        # Act
        restored = pickle.loads(pickle.dumps(original))

        # Assert
        assert restored._data_digest is None
        assert ContentHasher.hash(restored) == original_hash


class TestDataWithNoContentForm:
    def test_unpicklable_data_falls_back_to_a_per_instance_identity(self) -> None:
        # Arrange — a lock neither canonicalises nor pickles.
        first = _ArrayPayload(_frame(), threading.Lock())
        second = _ArrayPayload(_frame(), threading.Lock())

        # Act
        first_hash = ContentHasher.hash(first)

        # Assert
        assert "unhashable" not in first_hash
        assert first_hash == ContentHasher.hash(first)
        assert first_hash != ContentHasher.hash(second)

    def test_opaque_but_picklable_data_hashes_by_content(self) -> None:
        # Arrange — a plain object has no canonical form but pickles.
        first = _ArrayPayload(_frame(), _Picklable(3))
        same = _ArrayPayload(_frame(), _Picklable(3))
        other = _ArrayPayload(_frame(), _Picklable(4))

        # Act / Assert
        assert ContentHasher.hash(first) == ContentHasher.hash(same)
        assert ContentHasher.hash(first) != ContentHasher.hash(other)


class _Picklable:
    """A plain class: no hook, no schema, not a dataclass — only pickle reaches it."""

    def __init__(self, weight: int) -> None:
        self.weight = weight


class TestCyclicData:
    def test_cyclic_data_hashes_by_its_pickle(self) -> None:
        # Arrange — the field walk cannot follow a cycle; pickle can.
        first: list[Any] = [1]
        first.append(first)
        second: list[Any] = [2]
        second.append(second)

        # Act
        first_hash = ContentHasher.hash(_ArrayPayload(_frame(), first))

        # Assert
        assert "unhashable" not in first_hash
        assert first_hash != ContentHasher.hash(_ArrayPayload(_frame(), second))


class TestPickledBeforeTheDigestExisted:
    def test_a_payload_unpickled_from_old_state_hashes(self) -> None:
        # Arrange — exactly what unpickling a payload written by an older pirn
        # builds: ``__new__`` plus the old ``__dict__``, with no
        # ``_data_digest`` (re-pickling it here would go through this
        # version's ``__getstate__``, which adds the key).
        restored = _ArrayPayload.__new__(_ArrayPayload)
        restored.__dict__.update({"_metadata": _frame(), "_data": np.arange(4.0)})

        # Act
        digest = ContentHasher.hash(restored)

        # Assert
        assert digest == ContentHasher.hash(_ArrayPayload(_frame(), np.arange(4.0)))


@dataclass
class _WithDerivedState:
    """A dataclass that keeps state outside its fields."""

    seed: int

    def __post_init__(self) -> None:
        self.scale = 1.0


@dataclass
class _WithLateField:
    seed: int
    late: int = field(init=False)


class _WithPrivate(BaseModel):
    seed: int
    _secret: int = PrivateAttr(default=0)


class TestFieldWalkGaps:
    def test_state_outside_the_dataclass_fields_is_part_of_the_identity(self) -> None:
        # Arrange
        first, second = _WithDerivedState(1), _WithDerivedState(1)
        second.scale = 2.0

        # Act / Assert
        assert ContentHasher.hash(_ArrayPayload(_frame(), first)) != ContentHasher.hash(
            _ArrayPayload(_frame(), second)
        )

    def test_an_unset_init_false_field_does_not_crash(self) -> None:
        # Arrange
        unset = _WithLateField(1)
        set_late = _WithLateField(1)
        set_late.late = 5

        # Act
        unset_hash = ContentHasher.hash(_ArrayPayload(_frame(), unset))

        # Assert
        assert "unhashable" not in unset_hash
        assert unset_hash != ContentHasher.hash(_ArrayPayload(_frame(), set_late))

    def test_pydantic_private_attributes_are_part_of_the_identity(self) -> None:
        # Arrange
        first, second = _WithPrivate(seed=1), _WithPrivate(seed=1)
        second._secret = 9

        # Act / Assert
        assert ContentHasher.hash(_ArrayPayload(_frame(), first)) != ContentHasher.hash(
            _ArrayPayload(_frame(), second)
        )

    def test_the_dataclass_tag_names_the_module(self) -> None:
        walked = ContentHasher._canonicalise(_Wrapper(np.zeros(1)), by_content=True)

        assert isinstance(walked, dict)
        assert walked["__dataclass__"] == f"{__name__}._Wrapper"
