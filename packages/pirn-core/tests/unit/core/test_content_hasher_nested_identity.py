"""A hook-bearing value nested in a model still hashes by its identity (PIR-853).

``ContentHasher.hash`` honoured ``__pirn_canonical__`` for a value passed
directly or inside a plain list, tuple, set or dict, but hashed a pydantic model
through ``model_dump``, which renders such a value as its audit view.  Two
connectors of one class share an audit view, so ``Settings(connector=a)`` and
``Settings(connector=b)`` hashed alike.  The same happened in a ``deque``, a
dataclass or pydantic dataclass field, a nested model, model extras, and a
wrapper whose audit view embeds a connector's.  A plain object with no schema
hashed through ``repr()``, which carries its address, so a freed object's
successor at the same address matched it.

Every "distinct" case below hashed equal on ``main``.
"""

from __future__ import annotations

import dataclasses
import enum
import uuid
from collections import deque
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import Annotated, Any

import numpy as np
import pydantic.dataclasses
import pytest
from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_serializer

from pirn.connectors.http_connector import HttpConnector
from pirn.core.content_hasher import ContentHasher
from pirn.core.identity_field_plan import IdentityFieldPlan
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter_spec import ParameterSpec
from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.exceptions.unhashable_value_error import UnhashableValueError
from tests.unit.core.identity_reuse_subprocess import IdentityReuseSubprocess

_ARBITRARY = ConfigDict(arbitrary_types_allowed=True)


def _connector(url: str = "https://a.example/v1") -> HttpConnector:
    return HttpConnector(base_url=url)


# --- models holding a connector in each position --------------------------------


class Settings(BaseModel):
    model_config = _ARBITRARY
    connector: HttpConnector


class LooseSettings(BaseModel):
    connector: Any


class ListSettings(BaseModel):
    model_config = _ARBITRARY
    connectors: list[HttpConnector]


class Inner(BaseModel):
    model_config = _ARBITRARY
    connector: HttpConnector


class Outer(BaseModel):
    inner: Inner


class DequeSettings(BaseModel):
    model_config = _ARBITRARY
    connectors: deque[HttpConnector]


@dataclasses.dataclass
class PlainHolder:
    connector: Any


class HoldsDataclass(BaseModel):
    holder: PlainHolder


@pydantic.dataclasses.dataclass(config=_ARBITRARY)
class PydanticHolder:
    connector: HttpConnector


class HoldsPydanticDataclass(BaseModel):
    holder: PydanticHolder


class Wrapper(PirnOpaqueValue):
    """An opaque wrapper whose audit view embeds its connector's audit view."""

    def __init__(self, connector: HttpConnector) -> None:
        self.connector = connector

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {"wrapped": self.connector._pirn_audit_dict()}


class HoldsWrapper(BaseModel):
    model_config = _ARBITRARY
    wrapper: Wrapper


class ExtraSettings(BaseModel):
    model_config = ConfigDict(extra="allow")


class ById(BaseModel):
    by_id: dict[int, Any]


class Mixed(BaseModel):
    values: set[Any]


class Arrays(BaseModel):
    model_config = _ARBITRARY
    values: np.ndarray


@pytest.mark.parametrize(
    ("label", "build"),
    [
        ("typed field", lambda c: Settings(connector=c)),
        ("Any field", lambda c: LooseSettings(connector=c)),
        ("list field", lambda c: ListSettings(connectors=[c])),
        ("nested model", lambda c: Outer(inner=Inner(connector=c))),
        ("deque field", lambda c: DequeSettings(connectors=deque([c]))),
        ("stdlib dataclass field", lambda c: HoldsDataclass(holder=PlainHolder(connector=c))),
        ("pydantic dataclass field", lambda c: HoldsPydanticDataclass(holder=PydanticHolder(c))),
        ("wrapper field", lambda c: HoldsWrapper(wrapper=Wrapper(c))),
        ("wrapper", lambda c: Wrapper(c)),
        ("model extra", lambda c: ExtraSettings(connector=c)),
        ("model in a list", lambda c: [Settings(connector=c)]),
    ],
)
def test_two_connectors_in_the_same_position_hash_apart(label: str, build: Any) -> None:
    # Arrange — identically configured, so only their identities differ.
    first, second = build(_connector()), build(_connector())

    # Act / Assert
    assert ContentHasher.hash(first) != ContentHasher.hash(second), label


@pytest.mark.parametrize(
    "build",
    [
        lambda c: Settings(connector=c),
        lambda c: LooseSettings(connector=c),
        lambda c: Outer(inner=Inner(connector=c)),
        lambda c: HoldsDataclass(holder=PlainHolder(connector=c)),
        lambda c: Wrapper(c),
    ],
)
def test_the_same_connector_still_hashes_alike(build: Any) -> None:
    # Arrange
    connector = _connector()

    # Act / Assert — identity keying must not turn into a per-call nonce.
    assert ContentHasher.hash(build(connector)) == ContentHasher.hash(build(connector))


def test_a_set_holding_a_connector_and_plain_values_hashes_by_each_element() -> None:
    # Arrange — the shape the first attempt fell back to hashing raw, and lost.
    connector, other = _connector(), _connector()

    def build(c: HttpConnector, when: datetime) -> Mixed:
        return Mixed(values={c, when, Path("/data"), Decimal("1.50")})

    # Act
    base = ContentHasher.hash(build(connector, datetime(2020, 1, 1)))

    # Assert
    assert ContentHasher.hash(build(connector, datetime(2020, 1, 1))) == base
    assert ContentHasher.hash(build(connector, datetime(2099, 1, 1))) != base
    assert ContentHasher.hash(build(other, datetime(2020, 1, 1))) != base
    assert "unhashable" not in base


def test_int_keyed_dict_tells_apart_both_the_connector_and_the_datetime() -> None:
    # Arrange — regression from the first attempt: these two matched there.
    connector, other = _connector(), _connector()

    # Act
    base = ContentHasher.hash(ById(by_id={1: connector, 2: datetime(2020, 1, 1)}))

    # Assert
    assert ContentHasher.hash(ById(by_id={1: connector, 2: datetime(2020, 1, 1)})) == base
    assert ContentHasher.hash(ById(by_id={1: connector, 2: datetime(2099, 1, 1)})) != base
    assert ContentHasher.hash(ById(by_id={1: other, 2: datetime(2020, 1, 1)})) != base
    assert "unhashable" not in base


def test_an_array_in_a_model_hashes_by_content_not_by_its_elided_repr() -> None:
    # Arrange — numpy's repr elides the middle of a large array.
    first = np.zeros(5000)
    second = first.copy()
    second[2500] = 1.0

    # Act / Assert
    assert ContentHasher.hash(Arrays(values=first)) != ContentHasher.hash(Arrays(values=second))
    assert ContentHasher.hash(Arrays(values=first)) == ContentHasher.hash(
        Arrays(values=first.copy())
    )


# --- serializers are the author's word ------------------------------------------


class SerializedSettings(BaseModel):
    model_config = _ARBITRARY
    connector: HttpConnector

    @field_serializer("connector")
    def _endpoint(self, connector: HttpConnector) -> str:
        return str(connector._base_url)


class AnnotatedSettings(BaseModel):
    model_config = _ARBITRARY
    connector: Annotated[HttpConnector, PlainSerializer(lambda c: str(c._base_url))]


@pytest.mark.parametrize("model", [SerializedSettings, AnnotatedSettings])
def test_a_field_serializer_decides_the_fields_hash(model: type[BaseModel]) -> None:
    # Arrange
    a, a_again, b = _connector(), _connector(), _connector("https://b.example/v1")

    # Act / Assert — the serializer says the endpoint is the identity.
    assert ContentHasher.hash(model(connector=a)) == ContentHasher.hash(model(connector=a_again))
    assert ContentHasher.hash(model(connector=a)) != ContentHasher.hash(model(connector=b))


# --- no address ever stands in for an identity ----------------------------------


class Plain:
    """No schema, no hook, no audit view: its default repr carries its address."""


def test_a_plain_object_in_a_model_is_unhashable_rather_than_hashed_by_address() -> None:
    # Arrange
    model = LooseSettings(connector=Plain())

    # Act / Assert
    assert ContentHasher.hash(model) == "sha256:unhashable:LooseSettings"
    with pytest.raises(UnhashableValueError) as caught:
        ContentHasher.hash(model, strict=True)
    assert caught.value.type_name == "Plain"


def test_a_function_in_a_model_is_unhashable() -> None:
    # Act / Assert — a function's repr is ``<function f at 0x...>``.
    assert ContentHasher.hash(LooseSettings(connector=_connector)).startswith("sha256:unhashable:")


def test_a_plain_object_at_a_reused_address_never_matches_the_freed_one() -> None:
    # Act — on main this collided on about half the iterations (98/200).
    tally = IdentityReuseSubprocess.run("plain_in_model_hash", 200)

    # Assert
    assert tally["reuses"] > 0, f"no address was reused; the loop tested nothing: {tally}"
    assert tally["collisions"] == 0, tally


# --- hashes that must not move --------------------------------------------------


class Colour(enum.Enum):
    RED = "red"


class Row(BaseModel):
    id: int
    name: str
    score: float
    tags: list[str]


class Batch(BaseModel):
    rows: list[Row]
    meta: dict[str, int]


class Scalars(BaseModel):
    when: datetime
    day: date
    amount: Decimal
    colour: Colour
    key: uuid.UUID
    path: PurePosixPath
    note: str | None = None


class Loose(BaseModel):
    payload: Any
    by_id: dict[int, Any]


class Summary(PirnOpaqueValue):
    def __init__(self, rows: int) -> None:
        self.rows = rows

    def _pirn_audit_dict(self) -> dict[str, int]:
        return {"rows": self.rows}


class HoldsSummary(BaseModel):
    model_config = _ARBITRARY
    summary: Summary
    error: Any


# Computed on main (9ba45a7e) before this change.
_GOLDEN: dict[str, tuple[Any, str]] = {
    "row": (
        lambda: Row(id=1, name="a", score=0.5, tags=["x", "y"]),
        "sha256:95dff48b2719ed1333fc6a62c83142f72c185b92f17f4eb3243b244014c80e32",
    ),
    "batch": (
        lambda: Batch(
            rows=[Row(id=i, name=str(i), score=i / 2, tags=[]) for i in range(3)], meta={"n": 3}
        ),
        "sha256:32f51ea8e7ac014751c0c519e411a4045290d2e8bb57e2ef2b2ae72609452742",
    ),
    "scalars": (
        lambda: Scalars(
            when=datetime(2020, 1, 2, 3, 4, 5),
            day=date(2020, 1, 2),
            amount=Decimal("1.50"),
            colour=Colour.RED,
            key=uuid.UUID(int=7),
            path=PurePosixPath("/a/b"),
        ),
        "sha256:e8b55721bb0bd5a4cfc317bcf3abb510dd3ee10164ca8e01acb4970c09efe299",
    ),
    "loose": (
        lambda: Loose(payload={"k": [1, 2.5, "s", None]}, by_id={1: "x", 2: datetime(2020, 1, 1)}),
        "sha256:b2c76fae496bf7466ce0b3aca51ce4f87bc0c053624b33f8eb87013489319129",
    ),
    "holds_summary": (
        lambda: HoldsSummary(summary=Summary(4), error=ValueError("bad")),
        "sha256:dc8d2ea108e23ccc23da51893f502fb67792fde14fe1a9a69a1696d842c736f6",
    ),
    "knot_config": (
        lambda: KnotConfig(id="k"),
        "sha256:89a245273fb907302538dac221f5f7e56212bbc168dff31494f4ff4633288c1e",
    ),
    "parameter_spec": (
        lambda: ParameterSpec(name="x", type_=int, has_default=True, default=3),
        "sha256:5d059a3a5be03d428518895efe8fe2a90615497c64ee9901fba13d2ef3c7309e",
    ),
}


@pytest.mark.parametrize("name", sorted(_GOLDEN))
def test_a_model_without_hook_bearing_values_keeps_its_hash(name: str) -> None:
    # Arrange
    build, expected = _GOLDEN[name]

    # Act / Assert — includes models with Any fields, an opaque field without
    # a hook, an exception and a type in Any fields (address-free reprs).
    assert ContentHasher.hash(build()) == expected


# --- the per-class plan ----------------------------------------------------------


class Node(BaseModel):
    value: int
    child: Node | None = None


class Excluded(BaseModel):
    name: str
    transport: Annotated[Any, Field(default=None, exclude=True)] = None


class CycleA(BaseModel):
    b: CycleB | None = None
    payload: Any = None


class CycleB(BaseModel):
    a: CycleA | None = None


CycleA.model_rebuild()


def test_plain_data_models_are_never_walked() -> None:
    # Act / Assert
    assert IdentityFieldPlan.model_fields(Row) == ()
    assert IdentityFieldPlan.model_fields(Batch) == ()
    assert IdentityFieldPlan.model_fields(Scalars) == ()
    assert IdentityFieldPlan.model_fields(Node) == ()
    assert IdentityFieldPlan.model_fields(KnotConfig) == ()


def test_excluded_and_serialized_fields_are_not_walked() -> None:
    # Act / Assert
    assert IdentityFieldPlan.model_fields(Excluded) == ()
    assert IdentityFieldPlan.model_fields(SerializedSettings) == ()
    assert IdentityFieldPlan.model_fields(AnnotatedSettings) == ()


def test_a_cycle_does_not_hide_a_capable_field_whichever_class_is_planned_first() -> None:
    # Act — plan B first: its only field leads back to A, which holds Any.
    plan_b = IdentityFieldPlan.model_fields(CycleB)
    plan_a = IdentityFieldPlan.model_fields(CycleA)

    # Assert
    assert plan_b == ("a",)
    assert plan_a == ("b", "payload")
    first, second = _connector(), _connector()
    assert ContentHasher.hash(CycleB(a=CycleA(payload=first))) != ContentHasher.hash(
        CycleB(a=CycleA(payload=second))
    )


# --- the walk classifies by type, but asks a proxy instance ---------------------


class Proxy:
    """Forwards attribute reads to its target, the hook included."""

    def __init__(self, target: HttpConnector) -> None:
        self._target = target

    def __getattr__(self, name: str) -> Any:
        return getattr(self._target, name)


def test_a_proxy_answering_the_hook_through_getattr_is_still_found() -> None:
    # Arrange — the hook is not on Proxy's class, only reachable per instance.
    first, second = Proxy(_connector()), Proxy(_connector())

    # Act / Assert
    assert ContentHasher.hash(LooseSettings(connector=first)) != ContentHasher.hash(
        LooseSettings(connector=second)
    )


# --- the fast paths still find what the walk would ------------------------------


class AnyNode(BaseModel):
    value: int
    child: Any = None


def _chain(depth: int, bottom: Any) -> AnyNode:
    node = AnyNode(value=0, child=bottom)
    for i in range(1, depth):
        node = AnyNode(value=i, child=node)
    return node


@pytest.mark.parametrize(
    ("label", "build"),
    [
        ("deep in builtin nesting", lambda c: LooseSettings(connector={"a": [{"b": (1, [c])}]})),
        (
            "next to plain rows",
            lambda c: LooseSettings(connector=[{"id": i} for i in range(50)] + [c]),
        ),
        ("at the bottom of a model chain", lambda c: _chain(200, c)),
        ("in a dict at the bottom of a model chain", lambda c: _chain(50, {"k": [c]})),
    ],
)
def test_a_connector_behind_the_fast_paths_is_still_found(label: str, build: Any) -> None:
    # Arrange
    first, second = build(_connector()), build(_connector())

    # Act / Assert
    assert ContentHasher.hash(first) != ContentHasher.hash(second), label
    assert "unhashable" not in ContentHasher.hash(first), label


class HoldsList(PirnOpaqueValue):
    """An opaque wrapper whose state is a self-referencing list; never dumped."""

    def __init__(self, items: list[Any]) -> None:
        self.items = items

    def _pirn_audit_dict(self) -> dict[str, str]:
        return {"kind": "list holder"}


class HoldsListField(BaseModel):
    model_config = _ARBITRARY
    holder: HoldsList


def test_a_cycle_in_builtin_containers_behind_an_opaque_value_ends() -> None:
    # Arrange — the list contains itself twice: a sweep without limits would
    # double its work per level forever.
    def build(c: HttpConnector) -> HoldsListField:
        items: list[Any] = [c]
        items.append(items)
        items.append(items)
        return HoldsListField(holder=HoldsList(items))

    # Act
    first, second = build(_connector()), build(_connector())

    # Assert
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


# --- a mapping binds each connector to its key (PIR-895) -------------------------


class ByName(BaseModel):
    connectors: dict[str, Any]


@pytest.mark.parametrize(
    ("label", "build"),
    [
        ("dict field", lambda pairs: ByName(connectors=dict(pairs))),
        ("Any field", lambda pairs: LooseSettings(connector=dict(pairs))),
        ("model extra", lambda pairs: ExtraSettings(**dict(pairs))),
        ("dict in a list field", lambda pairs: LooseSettings(connector=[dict(pairs)])),
    ],
)
def test_swapping_which_key_holds_which_connector_changes_the_hash(label: str, build: Any) -> None:
    # Arrange — the dump sorts keys; contributions in insertion order lost the pairing.
    a, b = _connector(), _connector()

    # Act
    x_a = ContentHasher.hash(build([("x", a), ("y", b)]))
    x_b = ContentHasher.hash(build([("y", a), ("x", b)]))

    # Assert
    assert x_a != x_b, label


@pytest.mark.parametrize(
    ("label", "build"),
    [
        ("dict field", lambda pairs: ByName(connectors=dict(pairs))),
        ("Any field", lambda pairs: LooseSettings(connector=dict(pairs))),
        ("model extra", lambda pairs: ExtraSettings(**dict(pairs))),
    ],
)
def test_the_same_mapping_hashes_alike_whatever_its_insertion_order(label: str, build: Any) -> None:
    # Arrange
    a, b = _connector(), _connector()

    # Act
    forward = ContentHasher.hash(build([("x", a), ("y", b)]))
    backward = ContentHasher.hash(build([("y", b), ("x", a)]))

    # Assert
    assert forward == backward, label
