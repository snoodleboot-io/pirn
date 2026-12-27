"""``HookedValueCollector`` — the hash identities a pydantic dump leaves out.

:meth:`~pirn.core.content_hasher.ContentHasher.hash` hashes a pydantic model
through ``model_dump``, which renders an opaque value as its audit view.  For a
value with ``__pirn_canonical__`` (a connector, any type that states its own
identity) the audit view is not the identity: two connectors of one class dump
identically, so ``Settings(connector=a)`` and ``Settings(connector=b)`` hashed
alike and replay served one's recording to the other (PIR-853).

This collector walks a model's raw field values, guided by
:class:`~pirn.core.identity_field_plan.IdentityFieldPlan`, and returns the
canonical form of every hook-bearing value it meets, in dump order; a mapping's
are bound to their keys and sorted, because the dump sorts its keys.  The hasher
appends that list to the model's dumped form when it is not empty.  The dump
still records everything else, and where each opaque value sat; the list adds
which value it was.  Nothing is merged into the dump, so there is no shape to
line up and no case that falls back to hashing a whole raw container: an
element without a hook contributes nothing and keeps its dumped form.
"""

from __future__ import annotations

import dataclasses
import json
import operator
from collections.abc import Callable, Iterable, Mapping, Sequence, Set
from itertools import chain, compress, repeat
from typing import ClassVar

from pydantic import BaseModel

from pirn.core.identity_field_plan import IdentityFieldPlan
from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.core.shape_guard import ShapeGuard


class HookedValueCollector:
    """Collects canonical forms of hook-bearing values inside a model or opaque value.

    What the walk descends into:

    * a pydantic model: the fields in its plan, and any extra fields;
    * a dataclass (stdlib or pydantic): the fields in its plan;
    * a mapping (keys and values), whose contributions are recorded with their
      key and sorted, since the dump sorts keys; a sequence such as a ``list``,
      ``tuple`` or ``deque``; and a set, whose contributions are sorted so
      element order does not matter;
    * an opaque value with its own ``_pirn_audit_dict`` but no
      ``__pirn_canonical__`` (a wrapper whose audit view may embed a
      connector's audit view): its instance attributes.

    A value with ``__pirn_canonical__`` contributes its canonical form and is
    not descended into.  Everything else is a leaf and contributes nothing; the
    dump already holds it.  An opaque value whose audit view is the default
    identity token is a leaf too, since the token already identifies it.

    Every container, model and opaque value is visited at most once per path,
    so a cycle through an opaque value's attributes ends.

    The walk runs on the hashing hot path, over every element of an ``Any``
    field.  Which of the cases above applies depends only on a value's type, so
    it is decided once per type and cached (:meth:`_kind_of`).  The types found
    to be leaves are also kept as a set, so that:

    * a container whose elements are all leaves (``list[float]``, a ``dict``
      with ``str`` keys) is cleared by one ``issuperset`` over the element
      types, which runs in C;
    * a tree of builtin dicts, lists and tuples (rows of JSON-like data) is
      cleared level by level in C by :meth:`_plain_tree` before any
      per-element Python code runs;
    * a model in the last planned field of a model (a recursive ``child:
      Any``) is entered by a loop, not a call.

    With no hook-bearing value present, the walk adds a few percent to the
    hash of a model with ``Any`` fields, and nothing to a model without.
    """

    # Per-type kinds; see ``_classify``.
    _leaf: ClassVar[int] = 0
    _hooked: ClassVar[int] = 1
    _mapping: ClassVar[int] = 2
    _sequence: ClassVar[int] = 3
    _set_kind: ClassVar[int] = 4
    _model_kind: ClassVar[int] = 5
    _dataclass_kind: ClassVar[int] = 6
    _opaque: ClassVar[int] = 7
    _probe: ClassVar[int] = 8

    #: Kind by exact type.  Seeded with the commonest leaves; filled lazily.
    _kinds: ClassVar[dict[type[object], int]] = {
        str: 0,
        int: 0,
        float: 0,
        bool: 0,
        bytes: 0,
        type(None): 0,
    }
    #: The types in ``_kinds`` whose kind is ``_leaf``.
    _leaf_types: ClassVar[set[type[object]]] = {str, int, float, bool, bytes, type(None)}
    #: The containers :meth:`_plain_tree` sweeps level by level.
    _sweep_types: ClassVar[frozenset[type[object]]] = frozenset({dict, list, tuple})
    #: How many levels :meth:`_plain_tree` sweeps before leaving the rest to the walk.
    _sweep_depth: ClassVar[int] = 32
    #: How many containers :meth:`_plain_tree` sweeps before leaving the rest to the walk.
    _sweep_budget: ClassVar[int] = 1 << 21
    #: :meth:`IdentityFieldPlan.model_fields`, cached again here for the per-model lookup.
    _model_plans: ClassVar[dict[type[object], tuple[str, ...]]] = {}
    #: ``dict.values``, typed once for the sweep's ``map``.
    _dict_values: ClassVar[Callable[[dict[object, object]], Iterable[object]]] = dict[
        object, object
    ].values
    #: The attribute ``PirnOpaqueValue`` keeps an instance's identity nonce in.
    _nonce_attribute: ClassVar[str] = "_pirn_identity_nonce"

    def __init__(self, canonicalise: Callable[[object], object]) -> None:
        """Start an empty collection.

        Args:
            canonicalise: Turns a hook-bearing value into its canonical form,
                in the caller's hashing mode.
        """
        self._canonicalise = canonicalise
        self._found: list[object] = []
        self._open: set[int] = set()

    @staticmethod
    def of_model(model: BaseModel, canonicalise: Callable[[object], object]) -> list[object]:
        """Canonical forms of the hook-bearing values in ``model``'s fields.

        Costs one cached plan lookup for a model none of whose fields can hold
        such a value.

        Args:
            model: The model being hashed.
            canonicalise: See :meth:`__init__`.

        Returns:
            The forms, in field order; empty when there are none.
        """
        if not IdentityFieldPlan.model_fields(type(model)) and not model.__pydantic_extra__:
            return []
        collector = HookedValueCollector(canonicalise)
        collector._model(model)
        return collector._found

    @staticmethod
    def of_opaque(value: object, canonicalise: Callable[[object], object]) -> list[object]:
        """Canonical forms of the hook-bearing values inside an opaque value's state.

        Args:
            value: A value hashed through its pydantic serialiser (its audit
                view).
            canonicalise: See :meth:`__init__`.

        Returns:
            The forms; empty when ``value`` is not an opaque value with its own
            audit view, or holds none.
        """
        if not HookedValueCollector._has_own_audit_view(value):
            return []
        collector = HookedValueCollector(canonicalise)
        collector._open.add(id(value))
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            collector._dataclass(value)
        else:
            collector._attributes(value)
        return collector._found

    @staticmethod
    def _has_own_audit_view(value: object) -> bool:
        """Whether ``value`` defines an audit view other than the default identity token."""
        return HookedValueCollector._has_own_audit_view_type(type(value))

    @staticmethod
    def _has_own_audit_view_type(value_type: type[object]) -> bool:
        """Whether ``value_type`` defines an audit view other than the default identity token."""
        # The hook is looked up by name: any type may declare it.
        audit_view: object = getattr(value_type, "_pirn_audit_dict", None)
        default: object = PirnOpaqueValue._pirn_audit_dict  # pyright: ignore[reportPrivateUsage]  # compared, not called: the default audit view is the identity token
        return audit_view is not None and audit_view is not default

    @staticmethod
    def _kind_of(value_type: type[object]) -> int:
        """The cached kind of ``value_type``, classifying it on first sight."""
        kind = HookedValueCollector._kinds.get(value_type)
        if kind is None:
            kind = HookedValueCollector._classify(value_type)
            if kind == HookedValueCollector._leaf:
                HookedValueCollector._leaf_types.add(value_type)
            HookedValueCollector._kinds[value_type] = kind
        return kind

    @staticmethod
    def _classify(value_type: type[object]) -> int:
        """Decide what the walk does with an instance of ``value_type``.

        Checked in the order the walk honours them: the hook first, then the
        structures it descends into, then an opaque value with its own audit
        view.  Anything else, ``str``, numbers, ``datetime``, ``Decimal``,
        paths, enums, arrays and dataframes included, is a leaf: its dump is
        all it contributes.
        """
        walker = HookedValueCollector
        if issubclass(value_type, type):
            return walker._leaf
        # A dynamic hook by design, looked up by name as ContentHasher does.
        if getattr(value_type, "__pirn_canonical__", None) is not None:
            return walker._hooked
        if issubclass(value_type, BaseModel):
            return walker._model_kind
        if hasattr(value_type, "__getattr__"):
            # An instance may answer the hook lookup itself; ask each instance.
            return walker._probe
        if dataclasses.is_dataclass(value_type):
            return walker._dataclass_kind
        if issubclass(value_type, (str, bytes, bytearray)):
            return walker._leaf
        if issubclass(value_type, Mapping):
            return walker._mapping
        if issubclass(value_type, Set):
            return walker._set_kind
        if issubclass(value_type, Sequence):
            return walker._sequence
        if walker._has_own_audit_view_type(value_type):
            return walker._opaque
        return walker._leaf

    def _value(self, value: object, sweep: bool = True) -> None:
        """Collect from ``value``.

        Args:
            value: Any value met by the walk.
            sweep: Whether a builtin ``dict``, ``list`` or ``tuple`` may first
                be cleared by :meth:`_plain_tree`.  ``False`` for the elements
                of a container whose own sweep already failed: their subtrees
                were part of it, and sweeping them again would make the walk
                quadratic in depth.
        """
        walker = HookedValueCollector
        value_type = type(value)
        if value_type in walker._leaf_types:
            return
        kind = walker._kinds.get(value_type)
        if kind is None:
            kind = walker._kind_of(value_type)
            if kind == walker._leaf:
                return
        if kind == walker._probe:
            kind = walker._probe_kind(value)
            if kind == walker._leaf:
                return
        if kind == walker._hooked:
            self._found.append(self._canonicalise(value))
            return
        if sweep and value_type in walker._sweep_types and walker._plain_tree(value):
            return
        key = id(value)
        if key in self._open:
            return
        self._open.add(key)
        if kind == walker._mapping:
            self._items(value)  # pyright: ignore[reportArgumentType]  # classified as a Mapping
        elif kind == walker._sequence:
            self._elements(value)  # pyright: ignore[reportArgumentType]  # classified as a Sequence
        elif kind == walker._model_kind:
            self._model(value)  # pyright: ignore[reportArgumentType]  # classified as a BaseModel
        elif kind == walker._set_kind:
            self._set(value)  # pyright: ignore[reportArgumentType]  # classified as a Set
        elif kind == walker._dataclass_kind:
            self._dataclass(value)
        else:
            self._attributes(value)
        self._open.discard(key)

    @staticmethod
    def _probe_kind(value: object) -> int:
        """Classify an instance of a type with ``__getattr__``, which may answer the hook."""
        walker = HookedValueCollector
        if getattr(value, "__pirn_canonical__", None) is not None:
            return walker._hooked
        if dataclasses.is_dataclass(value):
            return walker._dataclass_kind
        if isinstance(value, (str, bytes, bytearray)):
            return walker._leaf
        if ShapeGuard.is_mapping(value):
            return walker._mapping
        if ShapeGuard.is_abstract_set(value):
            return walker._set_kind
        if ShapeGuard.is_sequence(value):
            return walker._sequence
        if walker._has_own_audit_view(value):
            return walker._opaque
        return walker._leaf

    @staticmethod
    def _plain_tree(root: object) -> bool:
        """Whether ``root`` is a tree of builtin dicts, lists and tuples over leaves only.

        A breadth-first sweep whose per-element work runs in C (``chain``,
        ``map``, ``compress``, set operations): per level, the dicts' keys must
        all be known leaves, and the types of the dicts' values and the lists'
        and tuples' elements must be known leaves or dicts, lists and tuples,
        which form the next level.  ``True`` proves nothing below ``root`` can
        contribute, so the walk skips it.  ``False`` means only "not proven":
        a type not yet classified, a hook, another container, or more than
        :attr:`_sweep_depth` levels or :attr:`_sweep_budget` containers.  The
        walk then takes over and decides, with its own cycle guard.  The two
        limits bound the sweep of a cyclic structure, which repeats containers
        within a level instead of ending.
        """
        walker = HookedValueCollector
        leaves = walker._leaf_types
        sweep = walker._sweep_types
        mappings: list[dict[object, object]]
        sequences: list[Iterable[object]]
        if ShapeGuard.is_dict(root):
            mappings = [root]
            sequences = []
        elif ShapeGuard.is_sequence(root):
            if leaves.issuperset(map(type, root)):
                return True  # a flat list or tuple of leaves, without copying it
            mappings = []
            sequences = [root]
        else:
            return False
        budget = walker._sweep_budget
        for _ in range(walker._sweep_depth):
            if mappings and not leaves.issuperset(map(type, chain.from_iterable(mappings))):
                return False  # a key that is not a known leaf
            elements: list[object] = list(
                chain(
                    chain.from_iterable(map(walker._dict_values, mappings)),
                    chain.from_iterable(sequences),
                )
            )
            element_types = list(map(type, elements))
            present = set(element_types)
            if present <= leaves:
                return True
            if not present - leaves <= sweep:
                return False
            mappings = (
                list(compress(elements, map(operator.is_, element_types, repeat(dict))))  # pyright: ignore[reportAssignmentType]  # the elements whose type is dict
                if dict in present
                else []
            )
            sequences = [  # pyright: ignore[reportAssignmentType]  # the elements whose type is list or tuple
                *(
                    compress(elements, map(operator.is_, element_types, repeat(list)))
                    if list in present
                    else ()
                ),
                *(
                    compress(elements, map(operator.is_, element_types, repeat(tuple)))
                    if tuple in present
                    else ()
                ),
            ]
            budget -= len(mappings) + len(sequences)
            if budget < 0:
                return False
        return False

    def _items(self, value: Mapping[object, object]) -> None:
        leaves = HookedValueCollector._leaf_types
        if leaves.issuperset(map(type, value)) and leaves.issuperset(map(type, value.values())):
            return
        self._keyed(value.items())

    def _keyed(self, pairs: Iterable[tuple[object, object]]) -> None:
        """Collect from a mapping's entries, each bound to its key.

        The hasher dumps a mapping with sorted keys, so contributions listed in
        insertion order would lose which key held which value:
        ``{"x": a, "y": b}`` and ``{"x": b, "y": a}`` would hash alike, and the
        same mapping built in another order would not (PIR-895).  Each entry
        that contributes is recorded with its key and sorted, like :meth:`_set`.
        """
        leaves = HookedValueCollector._leaf_types
        entries: list[list[object]] = []
        for key, item in pairs:
            key_found = self._sub(key) if type(key) not in leaves else []
            item_found = self._sub(item) if type(item) not in leaves else []
            if key_found or item_found:
                entries.append([HookedValueCollector._key_label(key), key_found, item_found])
        if entries:
            self._found.append({"__map__": HookedValueCollector._sorted_by_label(entries)})

    def _sub(self, value: object) -> list[object]:
        """What ``value`` alone contributes, sharing this walk's cycle guard."""
        element = HookedValueCollector(self._canonicalise)
        element._open = self._open
        element._value(value, sweep=False)
        return element._found

    @staticmethod
    def _key_label(key: object) -> object:
        """A JSON-safe label for a mapping key; ``None`` for a key that is not a leaf."""
        if type(key) not in HookedValueCollector._leaf_types:
            return None
        if isinstance(key, bytes):
            return ["bytes", key.hex()]
        return [type(key).__name__, key]

    def _elements(self, value: Sequence[object]) -> None:
        leaves = HookedValueCollector._leaf_types
        if leaves.issuperset(map(type, value)):
            return
        for item in value:
            if type(item) not in leaves:
                self._value(item, sweep=False)

    def _model(self, model: BaseModel) -> None:
        walker = HookedValueCollector
        leaves = walker._leaf_types
        kinds = walker._kinds
        model_kind = walker._model_kind
        plans = walker._model_plans
        opened = self._open
        # The models entered in tail position, still open until the chain ends.
        tail_keys: list[int] = []
        current: BaseModel | None = model
        while current is not None:
            state = current.__dict__
            plan = plans.get(type(current))
            if plan is None:
                plan = IdentityFieldPlan.model_fields(type(current))
                plans[type(current)] = plan
            extra = current.__pydantic_extra__
            last = plan[-1] if plan and not extra else None
            tail: BaseModel | None = None
            for name in plan:
                if name not in state:
                    continue
                item: object = state[name]
                item_type = type(item)
                if item_type in leaves:
                    continue
                if kinds.get(item_type) != model_kind:
                    self._value(item)
                    continue
                # A model in a model, e.g. a recursive ``child: Any``: skip the
                # general dispatch and, in tail position, the call frame too.
                key = id(item)
                if key in opened:
                    continue
                opened.add(key)
                if name is last:
                    tail_keys.append(key)
                    tail = item  # pyright: ignore[reportAssignmentType]  # classified as a BaseModel
                else:
                    self._model(item)  # pyright: ignore[reportArgumentType]  # classified as a BaseModel
                    opened.discard(key)
            if extra:
                self._keyed(extra.items())
            current = tail
        for key in tail_keys:
            opened.discard(key)

    def _dataclass(self, value: object) -> None:
        for name in IdentityFieldPlan.dataclass_fields(type(value)):
            # Framework code walking arbitrary dataclasses: the field names are
            # only known at runtime, so ``getattr`` is the read.  An unset
            # ``init=False`` field has nothing to contribute.
            self._value(getattr(value, name, None))

    def _attributes(self, value: object) -> None:
        state: object = getattr(value, "__dict__", None)
        if not ShapeGuard.is_str_keyed_dict(state):
            return
        for name in sorted(state):
            if name != HookedValueCollector._nonce_attribute:
                self._value(state[name])

    def _set(self, value: Set[object]) -> None:
        entries: list[list[object]] = []
        for item in value:
            found = self._sub(item)
            if found:
                entries.append(found)
        if entries:
            entries.sort(key=HookedValueCollector._sort_key)
            self._found.append({"__set__": entries})

    @staticmethod
    def _sort_key(entry: list[object]) -> str:
        return json.dumps(entry, separators=(",", ":"), sort_keys=True, default=repr)

    @staticmethod
    def _sorted_by_label(entries: list[list[object]]) -> list[list[object]]:
        """Mapping entries in exactly the order ``sort(key=_sort_key)`` gives, cheaper.

        An entry is ``[label, key_found, item_found]``, so its sort key is
        ``"[" + dumps(label) + "," + ...``.  ``dumps(label)`` is one complete JSON
        value, and no complete JSON value is a proper prefix of another, so two
        entries with different labels are ordered by their labels' dumps alone,
        at the same character the whole-entry comparison would decide on.  Only
        entries whose labels tie -- every non-leaf key labels ``None``, and two
        ``nan`` keys share a label -- need the whole entry dumped, and get it.
        Dumping just the label skips serialising every contribution, which was
        a fifth of hashing a mapping of hooked values (PIR-904).  The order, and
        so the hash, is byte-identical.  Both sorts are stable, as the single
        sort was.
        """
        sort_key = HookedValueCollector._sort_key
        labelled = [(sort_key([entry[0]]), entry) for entry in entries]
        labelled.sort(key=operator.itemgetter(0))
        ordered: list[list[object]] = []
        start = 0
        while start < len(labelled):
            end = start + 1
            while end < len(labelled) and labelled[end][0] == labelled[start][0]:
                end += 1
            group = [entry for _, entry in labelled[start:end]]
            if len(group) > 1:
                group.sort(key=sort_key)
            ordered.extend(group)
            start = end
        return ordered
