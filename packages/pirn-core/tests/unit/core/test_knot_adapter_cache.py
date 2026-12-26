"""``Knot.__init__`` builds a class's adapters and signature once (PIR-904).

Rebuilding the pydantic ``TypeAdapter``s and ``inspect.signature`` for every
instance was ~80% of constructing a knot.  Both depend only on the class.
"""

from __future__ import annotations

import inspect
import unittest
import unittest.mock
from typing import Any, Generic, TypeVar

from pydantic import TypeAdapter

from pirn.core import knot as knot_module
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

T = TypeVar("T")


class _Typed(Knot):
    async def process(self, x: int, label: str, **_: Any) -> list[int]:
        return [x]


class _Generic(Knot, Generic[T]):
    async def process(self, x: int, **_: Any) -> int:
        return x


class _CountingTypeAdapter:
    """Counts adapters built through ``pirn.core.knot``'s ``TypeAdapter`` name."""

    def __init__(self) -> None:
        self.built = 0

    def __call__(self, *args: Any, **kwargs: Any) -> TypeAdapter[Any]:
        self.built += 1
        return TypeAdapter(*args, **kwargs)


class TestAdaptersAreBuiltOncePerClass(unittest.TestCase):
    def test_a_second_instance_builds_no_adapter_and_reads_no_signature(self) -> None:
        # Arrange
        first = _Typed(x=1, label="a", _config=KnotConfig(id="first"))
        counter = _CountingTypeAdapter()
        real_signature = inspect.signature
        signatures: list[object] = []

        # design-decision-override: a spy that wraps the real function needs its closure.
        def counting_signature(obj: Any, *args: Any, **kwargs: Any) -> inspect.Signature:
            signatures.append(obj)
            return real_signature(obj, *args, **kwargs)

        # Act
        with (
            unittest.mock.patch.object(knot_module, "TypeAdapter", counter),
            unittest.mock.patch.object(inspect, "signature", counting_signature),
        ):
            second = _Typed(x=2, label="b", _config=KnotConfig(id="second"))

        # Assert
        self.assertEqual(counter.built, 0)
        self.assertEqual(signatures, [])
        self.assertEqual(set(second._mutable_input_adapters), set(first._mutable_input_adapters))
        self.assertIsNot(second._mutable_input_adapters, first._mutable_input_adapters)

    def test_cached_adapters_still_validate(self) -> None:
        # Arrange
        _Typed(x=1, label="a", _config=KnotConfig(id="warm"))

        # Act / Assert: the literal is checked against the cached ``int`` adapter.
        with self.assertRaisesRegex(TypeError, "config value failed validation"):
            _Typed(x="not an int", label="b", _config=KnotConfig(id="bad"))

    def test_a_parametrised_generic_shares_its_classs_adapters(self) -> None:
        # Arrange
        plain = _Generic(x=1, _config=KnotConfig(id="plain"))

        # Act
        param = _Generic[str](x=2, _config=KnotConfig(id="param"))

        # Assert
        self.assertIs(type(param), _Generic)
        self.assertEqual(set(param._mutable_input_adapters), set(plain._mutable_input_adapters))

    def test_replacing_process_rebuilds_the_adapters(self) -> None:
        # Arrange
        class Swappable(Knot):
            async def process(self, x: int, **_: Any) -> int:
                return x

        Swappable(x=1, _config=KnotConfig(id="before"))

        # design-decision-override: a replacement method defined where it is patched in.
        async def wider(self: Any, x: str, y: int, **_: Any) -> str:
            return x

        # Act
        with unittest.mock.patch.object(Swappable, "process", wider):
            after = Swappable(x="s", y=2, _config=KnotConfig(id="after"))

        # Assert
        self.assertEqual(set(after._mutable_input_adapters), {"x", "y"})


if __name__ == "__main__":
    unittest.main()
