"""``ContentHasher`` — content-addressed hashing of values.

Lineage records reference values by hash, not by content.  Two runs that
produce the same value should produce the same hash, regardless of which
process / machine / Python session computed it.  We therefore use a
*canonical* serialisation: the same Python value always serialises to the
same bytes.

For Pydantic models we use the model's own JSON serialisation (deterministic
field order), plus the identity of every value inside it that defines
``__pirn_canonical__``, which the dump reduces to its audit view (PIR-853, see
:class:`~pirn.core.hooked_value_collector.HookedValueCollector`).  For
everything else we recurse into containers; a value with no canonical form is
unhashable.  A value the model dump cannot serialise is rendered by
:meth:`ContentHasher._opaque_fallback`, which never hashes an object address.

Arrays and dataframes (numpy, pandas, polars, Arrow) are identified by dtype,
shape and a digest of their raw bytes — see
:class:`~pirn.core.columnar_canonicaliser.ColumnarCanonicaliser` — so a large array
costs one pass over its memory and never a JSON rendering of its elements.

Two views of a value
--------------------
:meth:`ContentHasher.hash` identifies a value the way lineage always has: an
opaque value contributes its ``__pirn_canonical__`` form, or failing that the
audit view its pydantic schema emits.  :meth:`ContentHasher.content_digest`
identifies a value *by content*: dataclasses and pydantic models are walked
field by field rather than summarised by their audit view, and a leaf with no
canonical form is digested from its pickle.  ``Payload`` uses the second for its
``data`` (PIR-884), so two payloads with equal frames and different data never
hash alike, while the audit view persisted to run history stays small.

The hash is sha256 over the canonical bytes, encoded as hex.  Hex (not
base64) because hashes appear in logs and JSON often, where hex is the
universal-readable form.

Canonical-form version
----------------------
:attr:`ContentHasher.canonical_version` names the canonical form in force, and
every run records it (``RunResult.runtime_info["pirn_canonical_version"]``), so
a hash in lineage can always be traced to the form that produced it.  Any
change to a value's canonical form bumps it here, in this one place.

A changed form must be structurally distinct from the one it replaces, so an
old hash can never equal a new one for a different value; a form that does
not change keeps its hash.  The version is deliberately *not* mixed into every
digest: hashes outlive the process — ``RowHasher`` row hashes stored in user
tables drive SCD change detection, idempotency keys go to remote backends —
and moving all of them would make every stored row look changed.

Version 2 (PIR-904) changed exactly these forms, and nothing else:

* ``bytes`` longer than :attr:`ContentHasher._inline_bytes_max` are identified
  by length and SHA-256, taken directly over the bytes, instead of being
  hex-encoded into the JSON (``{"__bytes__": {"length": n, "sha256": h}}``
  rather than ``{"__bytes__": "<hex>"}``).  Shorter ones keep their form.
* ``AgentMessage`` (pirn-agents) declares ``__pirn_canonical__``.
* ``ConversationPayload`` digests its data as a chain of per-message digests
  (:meth:`ContentHasher.chain_digest`).

The JSON is also streamed into the hash rather than built as one string; that
changes no hash.
"""

from __future__ import annotations

import dataclasses
import hashlib
import logging
import pickle
from collections.abc import Callable
from functools import partial
from typing import Any, ClassVar

from pydantic import BaseModel, TypeAdapter

from pirn.core.canonical_json_stream import CanonicalJsonStream
from pirn.core.columnar_canonicaliser import ColumnarCanonicaliser
from pirn.core.hooked_value_collector import HookedValueCollector
from pirn.core.shape_guard import ShapeGuard
from pirn.core.unhashable_error import UnhashableError
from pirn.exceptions.unhashable_value_error import UnhashableValueError


class ContentHasher:
    """Stateless utility computing stable content hashes for lineage joins.

    Exposed as static methods so call sites do not need to instantiate the
    hasher — mirrors :class:`pirn.engine.shed.cycle_detector.CycleDetector`.
    """

    _logger: ClassVar[logging.Logger] = logging.getLogger(__name__)

    #: Version of the canonical form.  Bump it — and only here — whenever a
    #: value's canonical form changes (see the module docstring).  1 was every
    #: release before PIR-904; each run records it in ``runtime_info``.
    canonical_version: ClassVar[int] = 2

    #: Longest ``bytes`` hex-encoded into the canonical JSON.  A longer one is
    #: identified by its length and SHA-256 (canonical form 2): the hex form
    #: cost 6x its size in memory and a full rendering pass.  Part of the
    #: canonical form — changing it changes hashes.
    _inline_bytes_max: ClassVar[int] = 64 * 1024

    #: Cache to avoid rebuilding ``TypeAdapter`` per ``_canonicalise`` call.
    #: Constructing a TypeAdapter walks the type and builds a schema/validator
    #: pair (~10-100 µs); at millions of canonicalisations per tapestry the
    #: cost compounds. Keyed by the runtime type so different concrete types
    #: remain isolated.
    _type_adapter_cache: ClassVar[dict[type, TypeAdapter[Any]]] = {}

    #: Widest ``int`` encoded as a plain JSON number. 2000 bits is about 602
    #: decimal digits, under the 640-digit floor ``sys.set_int_max_str_digits``
    #: accepts, so the plain encoding can never hit the conversion limit
    #: whatever the process configured; wider ints are tagged in hex. Every
    #: int of up to 2000 bits keeps the hash it had before.
    _max_plain_int_bits: ClassVar[int] = 2000

    #: What CPython's default ``repr`` (and that of functions, locks,
    #: generators, ...) puts before an object's address.
    _address_marker: ClassVar[str] = " at 0x"

    @staticmethod
    def hash(value: Any, *, strict: bool = False) -> str:
        """Return a stable hex sha256 of ``value`` suitable for lineage joins.

        Algorithm:
            1. Recursively canonicalise ``value`` via :meth:`_canonicalise`
               into a JSON-serialisable form (sorted-key mappings, tagged
               containers, hook/schema fallbacks for opaque leaves).
            2. If canonicalisation hits a leaf with no canonical form at all
               — no ``__pirn_canonical__``, no pydantic core schema, not a
               recognised container — :meth:`_canonicalise` raises
               ``UnhashableError`` naming that leaf's type. ``strict=True``
               re-raises it as :class:`~pirn.exceptions.unhashable_value_error.UnhashableValueError`;
               ``strict=False`` (the default) swallows it and returns a
               ``sha256:unhashable:<top-level type>`` sentinel instead, since
               most callers only need *a* stable-looking key and would
               rather get one than crash.
            3. Otherwise, JSON-encode the canonical form with tight
               separators and no key sorting (canonicalisation already
               sorted mapping keys), streamed in chunks into SHA-256, and
               return its hex digest prefixed ``sha256:``.  Containers are walked with an explicit
               stack, so nesting depth is not limited by the interpreter's
               recursion limit.

        Stability rules
        ---------------
        * Pydantic models: hash of the model's JSON serialisation with sorted
          keys.  Two structurally identical models hash the same.  A value
          inside the model that defines ``__pirn_canonical__`` (in a field, a
          nested model, a container, a dataclass or an opaque wrapper's state)
          adds that canonical form, since the dump renders only its audit view.
          Which fields can hold one is decided once per model class
          (:class:`~pirn.core.identity_field_plan.IdentityFieldPlan`); a model
          none of whose fields can hashes exactly its dump.
        * Mappings (dict): keys are sorted (lexicographic on str(key)) before
          serialisation.
        * Sequences (list, tuple): element order is preserved (it is part of
          the value).
        * Sets / frozensets: elements are hashed individually then sorted; the
          set hash is order-independent.
        * Primitives (str, int, float, bool, None): JSON-encoded. An ``int``
          wider than :attr:`_max_plain_int_bits` is tagged
          ``{"__bigint__": hex}`` instead: JSON renders ints in decimal, and
          CPython refuses a decimal conversion past
          ``sys.get_int_max_str_digits()`` (4300 digits by default, 640 at the
          lowest setting), so a huge int would otherwise raise ``ValueError``.
        * numpy / pandas / polars / Arrow values: dtype, shape and a digest of
          the raw bytes (:class:`~pirn.core.columnar_canonicaliser.ColumnarCanonicaliser`).
        * Bytes: hex-encoded then JSON-wrapped up to
          :attr:`_inline_bytes_max`; past it, their length and SHA-256.
        * Anything else has no canonical form: the ``sha256:unhashable:<type>``
          sentinel, or :class:`~pirn.exceptions.unhashable_value_error.UnhashableValueError`
          when ``strict=True``.  That includes a model holding an object whose
          only rendering is a ``repr`` carrying its address, and a value whose
          own hook or pydantic dump recurses past the recursion limit (plain
          nesting of containers never does).

        Args:
            value: The value to hash.
            strict: When ``True``, raise
                :class:`~pirn.exceptions.unhashable_value_error.UnhashableValueError`
                (naming the innermost offending type) instead of returning
                the ``sha256:unhashable:<type>`` sentinel for a value with no
                canonical form. Defaults to ``False`` — unchanged legacy
                behaviour.

        Raises:
            UnhashableValueError: If ``strict`` is ``True`` and ``value``
                contains a leaf with no canonical form.
        """
        try:
            try:
                return ContentHasher._hash_canonical(value, strict=strict, by_content=False)
            except RecursionError as exc:
                # Containers are walked iteratively; only a hook, a pydantic
                # dump or a set element's recursion can get here.  No canonical
                # form could be built, which is what "unhashable" means.
                raise UnhashableError(type_name=type(value).__name__) from exc
        except UnhashableError as exc:
            if strict:
                raise UnhashableValueError(type_name=exc.type_name) from exc
            return f"sha256:{UnhashableError.sentinel}:{type(value).__name__}"

    @staticmethod
    def content_digest(value: Any) -> str:
        """Return a stable ``sha256:`` digest of ``value`` identified by its content.

        Unlike :meth:`hash`, an opaque value is never reduced to its audit view:

        * a ``__pirn_canonical__`` hook is still honoured first — its author said
          what identifies the value;
        * dataclass instances and pydantic models are walked field by field, so
          a wrapper such as ``MLFeatures`` contributes its arrays rather than its
          row count;
        * a leaf with no canonical form at all is digested from its pickle
          (protocol 5, out-of-band buffers hashed in place).  Pickle bytes are
          deterministic for a given object state and library version, so two
          equal values digest alike; a value whose pickle is not reproducible
          across processes (one holding a ``set`` of strings, say) only ever
          digests *differently*, never falsely alike.
        * a value too deeply nested — or cyclic — for the field walk is
          digested from its pickle as a whole, which follows references.

        Limitation: a pickled leaf is identified by what its pickle records. A
        type whose ``__getstate__`` or ``__reduce__`` drops part of its state
        (a cache, a handle, a field it rebuilds on load) digests equal to
        another instance that differs only in that state. Give such a type a
        ``__pirn_canonical__`` hook naming everything that identifies it.

        Args:
            value: The value to digest.

        Returns:
            ``"sha256:<hex>"``.

        Raises:
            UnhashableValueError: If ``value`` contains a leaf that has no
                canonical form and cannot be pickled either.
        """
        try:
            try:
                return ContentHasher._hash_canonical(value, strict=True, by_content=True)
            except RecursionError:
                try:
                    whole = ContentHasher._pickle_digest(value)
                except RecursionError as exc:
                    # Pickle recurses too; past its limit there is no content
                    # form, and the caller falls back to an identity token.
                    raise UnhashableError(type_name=type(value).__name__) from exc
                return ContentHasher._hash_canonical(whole, strict=True, by_content=True)
        except UnhashableError as exc:
            raise UnhashableValueError(type_name=exc.type_name) from exc

    @staticmethod
    def _hash_canonical(value: object, *, strict: bool, by_content: bool) -> str:
        """Stream ``value``'s canonical JSON into SHA-256 and return the ``sha256:`` digest.

        The JSON is never built as one string: :class:`CanonicalJsonStream`
        writes it in chunks, walking containers with an explicit stack, so a
        large value costs no full-size copy and a deeply nested one cannot hit
        the recursion limit.  The bytes hashed are exactly ``json.dumps`` of the
        canonical form, so streaming changes no hash.
        """
        digest = hashlib.sha256()
        CanonicalJsonStream(
            digest.update, ContentHasher._stream_step, ContentHasher._max_plain_int_bits
        ).feed(value, by_content)
        return f"sha256:{digest.hexdigest()}"

    @staticmethod
    def chain_digest(previous: str | None, digest: str) -> str:
        """Extend a hash chain by one element's digest.

        ``chain_digest(None, d1)`` starts a chain; ``chain_digest(c1, d2)``
        extends it.  A sequence identified by the chain of its elements' own
        (cached) digests can append an element at the cost of one short hash,
        where re-hashing the whole sequence would cost a pass over all of it —
        ``ConversationPayload`` keys a conversation this way (PIR-904).

        Args:
            previous: The chain so far, or ``None`` for an empty chain.
            digest: The next element's digest.

        Returns:
            The extended chain, as hex.
        """
        start = previous if previous is not None else "pirn:chain"
        return hashlib.sha256(f"{start}|{digest}".encode()).hexdigest()

    @staticmethod
    def _stream_step(value: object, by_content: bool) -> tuple[Any, ...]:
        """:meth:`_step` for the stream, which carries no ``strict`` flag."""
        return ContentHasher._step(value, strict=False, by_content=by_content)

    @staticmethod
    def _opaque_fallback(opaque_value: Any) -> Any:
        """Render a value a Pydantic model dump cannot serialise natively.

        In order:

        * the established ``_pirn_audit_dict()`` contract;
        * an array or dataframe: its canonical form (dtype, shape, digest), not
          its ``repr``, which elides the middle of a large array;
        * a value with ``__pirn_canonical__``: its canonical form;
        * any other value: its ``repr``, unless that repr carries an object
          address (``<Foo object at 0x...>``, a function, a lock).  An address
          is not an identity: CPython hands a freed object's address to the
          next allocation, so two different objects would hash alike
          (PIR-853).  Such a value is unhashable instead, exactly as it is
          when hashed on its own, and replay refuses rather than matching.

        Raises:
            UnhashableError: For a value whose only rendering is an address.
        """
        if hasattr(opaque_value, "_pirn_audit_dict"):
            return opaque_value._pirn_audit_dict()
        columnar = ColumnarCanonicaliser.canonical(opaque_value, ContentHasher._canonicalise)
        if columnar is not None:
            return columnar
        # A dynamic hook by design, looked up by name.
        if getattr(opaque_value, "__pirn_canonical__", None) is not None:
            return ContentHasher._canonicalise(opaque_value)
        rendered = repr(opaque_value)
        if ContentHasher._address_marker in rendered:
            raise UnhashableError(type_name=type(opaque_value).__name__)
        return rendered

    @staticmethod
    def _is_builtin_container(value: object) -> bool:
        """Whether ``value`` is a builtin container ``_canonicalise`` walks itself."""
        return isinstance(value, (list, tuple, dict, set, frozenset))

    @staticmethod
    def _canonicalise(value: object, *, strict: bool = False, by_content: bool = False) -> object:
        """Convert ``value`` into its JSON-serialisable canonical form, as a tree.

        :meth:`hash` does not build this tree: it streams the same form's JSON
        (:meth:`_hash_canonical`).  The tree is what the recursion callbacks of
        :class:`ColumnarCanonicaliser` and :class:`HookedValueCollector` embed,
        and it shares :meth:`_step` with the stream, so the two never differ.

        We use prefixed type tags ("__bytes__", "__set__", etc.) to ensure
        distinguishable hashes for values that would otherwise collide once
        serialised.  Without the tags, ``{"x": 1}`` and ``["x", 1]`` could in
        principle hash the same after JSON serialisation; with the tags they
        cannot.  Every tag is a JSON object, and every user mapping is wrapped in
        ``__map__``, so no tagged form can be spelled by user data.

        Two extension hooks are honoured ahead of the built-in branches:

        * ``__pirn_canonical__()`` — sanctioned, type-controlled hook. A type
          that wants explicit control over its content-hash form returns a
          primitive (dict / list / str / int / etc.) and ``_canonicalise``
          recurses into the result. This is the preferred form because it is
          cheap (no pydantic round-trip) and makes the canonical shape
          visible at the call site of the hook.
        * Pydantic-aware fallback for types declaring
          ``__get_pydantic_core_schema__`` but **not** subclassing
          ``BaseModel`` (e.g. frozen dataclasses backed by
          :class:`PirnOpaqueValue`). ``TypeAdapter.dump_python`` honours the
          type's custom serialiser, producing a JSON-friendly dict that we
          then canonicalise normally. Without this branch the canonicaliser
          walks dataclass ``type`` fields and hits ``UnhashableError`` for
          anything containing a ``Mapping[str, type]`` (DataSchema columns).
          Skipped when ``by_content`` is set: that serialiser emits the audit
          view, which summarises rather than identifies.

        Args:
            value: The value to canonicalise.
            strict: Forwarded to the one recursive call that does not go
                through ``_canonicalise`` itself — the per-element sub-hash
                inside the set/frozenset branch. Every other branch recurses
                via ``_canonicalise``, and ``UnhashableError`` from a nested
                call propagates unmodified regardless of ``strict`` — this
                method never catches it, only :meth:`hash` does.
            by_content: Identify opaque values by content rather than by audit
                view — see :meth:`content_digest`.
        """
        # Primitive isinstance check FIRST — common case; avoids the
        # ``hasattr`` exception path for every plain int/str/bool/None.
        if value is None or isinstance(value, (bool, float, str)):
            return value
        if isinstance(value, int):
            if value.bit_length() > ContentHasher._max_plain_int_bits:
                return {"__bigint__": hex(value)}
            return value
        value_type = type(value)
        if value_type is dict or value_type is list or value_type is tuple:
            return ContentHasher._container_form(value, strict=strict, by_content=by_content)
        step = ContentHasher._step(value, strict=strict, by_content=by_content)
        kind = step[0]
        canonicalise = ContentHasher._canonicalise
        if kind == "node":
            return step[1]
        if kind == "seq":
            return {
                "__seq__": [canonicalise(e, strict=strict, by_content=step[2]) for e in step[1]]
            }
        if kind == "map":
            mapping, keys, mode = step[1], step[2], step[3]
            return {
                "__map__": [
                    [
                        canonicalise(k, strict=strict, by_content=mode),
                        canonicalise(mapping[k], strict=strict, by_content=mode),
                    ]
                    for k in keys
                ]
            }
        if kind == "wrap":
            form: dict[str, object] = dict(step[1])
            form[step[2]] = canonicalise(step[3], strict=strict, by_content=step[4])
            form.update(step[5])
            return form
        return canonicalise(step[1], strict=strict, by_content=step[2])

    @staticmethod
    def _step(value: object, *, strict: bool, by_content: bool) -> tuple[Any, ...]:
        """Classify one value that is not a primitive or an exact builtin container.

        Returns one of the step shapes :class:`CanonicalJsonStream` documents
        (``node``, ``seq``, ``map``, ``redirect``, ``wrap``).  Containers come
        back unwalked, so the caller decides how to walk them: the stream
        iteratively, :meth:`_canonicalise` as a tree.
        """
        if isinstance(value, bytes):
            if len(value) <= ContentHasher._inline_bytes_max:
                return ("node", {"__bytes__": value.hex()})
            # Canonical form 2: digested directly, one pass and no hex rendering.
            return (
                "node",
                {"__bytes__": {"length": len(value), "sha256": hashlib.sha256(value).hexdigest()}},
            )
        # Sanctioned hook — types control their canonical form explicitly
        # when this is defined.
        # A dynamic hook by design: any type may declare it, so it is looked up
        # by name rather than through a base class.
        canonical_hook = getattr(value, "__pirn_canonical__", None)
        if canonical_hook is not None:
            return ("redirect", canonical_hook(), by_content)
        recurse = partial(ContentHasher._canonicalise, strict=strict, by_content=by_content)
        # Builtin containers are never array data: skip the library probes.
        if not ContentHasher._is_builtin_container(value):
            columnar = ColumnarCanonicaliser.canonical(value, recurse)
            if columnar is not None:
                return ("node", columnar)
        if by_content:
            by_fields = ContentHasher._fields_by_content(value, recurse)
            if by_fields is not None:
                return ("node", by_fields)
        elif isinstance(value, BaseModel):
            # Model JSON, then re-canonicalise the resulting dict so nested
            # non-Pydantic values are handled consistently.
            #
            # Pass a fallback to handle opaque payload types (PirnOpaqueValue
            # dataclasses with np.ndarray fields) that pydantic's runtime
            # dict[str, Any] serialiser cannot reach via __get_pydantic_core_schema__
            # alone; see _opaque_fallback for what it renders and what it refuses.
            dumped_model = value.model_dump(mode="json", fallback=ContentHasher._opaque_fallback)
            # The dump renders a hook-bearing value as its audit view; add the
            # identities it left out.  Only when there are any, so every other
            # model keeps the form it always had.
            hooked = HookedValueCollector.of_model(value, recurse)
            tail: list[tuple[str, object]] = [("hooked", hooked)] if hooked else []
            return (
                "wrap",
                [("__model__", value.__class__.__name__)],
                "data",
                dumped_model,
                False,
                tail,
            )
        # Pydantic-aware fallback for non-``BaseModel`` types declaring a
        # custom core schema. Excludes containers so the dedicated branches
        # below remain authoritative. ``TypeAdapter`` instances are cached
        # per concrete type to amortise schema-construction cost.
        elif not ContentHasher._is_builtin_container(value) and hasattr(
            type(value), "__get_pydantic_core_schema__"
        ):
            value_type = type(value)
            try:
                adapter = ContentHasher._type_adapter_cache.get(value_type)
                if adapter is None:
                    adapter = TypeAdapter(value_type)
                    ContentHasher._type_adapter_cache[value_type] = adapter
                dumped = adapter.dump_python(value, mode="json")
            except Exception:
                # Fall through to the container/Mapping/Sequence branches
                # below; if those also fail we end up at ``UnhashableError``.
                ContentHasher._logger.warning(
                    "ContentHasher: TypeAdapter.dump_python failed for %s; "
                    "falling back to container canonicalisation",
                    value_type,
                    exc_info=True,
                )
            else:
                # A wrapper's audit view may embed a connector's audit view;
                # add the identities of the hook-bearing values it holds.
                hooked = HookedValueCollector.of_opaque(value, recurse)
                if hooked:
                    return ("wrap", [], "__opaque__", dumped, False, [("hooked", hooked)])
                return ("redirect", dumped, False)
        if ShapeGuard.is_abstract_set(value):
            # Hash each element separately, then sort element-hashes for an
            # order-independent canonical form. ``_hash_canonical`` does not
            # catch ``UnhashableError``, so a nested failure reaches the outer
            # ``hash()`` call's ``except`` rather than being absorbed into a
            # per-element sentinel.
            element_hashes = sorted(
                ContentHasher._hash_canonical(e, strict=strict, by_content=by_content)
                for e in value
            )
            return ("node", {"__set__": element_hashes})
        if ShapeGuard.is_mapping(value) or (
            ShapeGuard.is_sequence(value) and not isinstance(value, (str, bytes))
        ):
            return ContentHasher._container_step(value, by_content)
        if by_content:
            return ("node", ContentHasher._pickle_digest(value))
        # Opaque type — bail.  Caller produces the UNHASHABLE marker (or, in
        # strict mode, UnhashableValueError naming this exact type).
        raise UnhashableError(type_name=type(value).__name__)

    @staticmethod
    def _container_step(value: object, by_content: bool) -> tuple[Any, ...]:
        """The ``map`` step of a mapping, the ``seq`` step of any other sequence."""
        if ShapeGuard.is_mapping(value):
            # Sort by str(key) for determinism.  Keys must serialise to strings
            # in JSON anyway.
            return ("map", value, sorted(value.keys(), key=str), by_content)
        if ShapeGuard.is_sequence(value):
            return ("seq", value, by_content)
        raise UnhashableError(type_name=type(value).__name__)

    @staticmethod
    def _container_form(value: object, *, strict: bool, by_content: bool) -> object:
        """``__map__`` form of a mapping, ``__seq__`` form of any other sequence.

        Recurses through :meth:`_canonicalise` directly rather than through a
        ``partial``: this is the hot path of every small value.
        """
        canonicalise = ContentHasher._canonicalise
        if ShapeGuard.is_mapping(value):
            # Sort by str(key) for determinism.  Keys must serialise to strings
            # in JSON anyway.
            return {
                "__map__": [
                    [
                        canonicalise(k, strict=strict, by_content=by_content),
                        canonicalise(value[k], strict=strict, by_content=by_content),
                    ]
                    for k in sorted(value.keys(), key=str)
                ]
            }
        if ShapeGuard.is_sequence(value):
            return {
                "__seq__": [canonicalise(e, strict=strict, by_content=by_content) for e in value]
            }
        raise UnhashableError(type_name=type(value).__name__)

    @staticmethod
    def _fields_by_content(value: object, recurse: Callable[[object], object]) -> object | None:
        """Field-by-field form of a dataclass or pydantic model, else ``None``.

        The field values are canonicalised by content, so an array held by a
        ``PirnOpaqueValue`` dataclass contributes its bytes, not the summary
        its ``_pirn_audit_dict`` reports.

        The fields are not always the whole state.  A dataclass may set
        attributes that are not fields (in ``__post_init__``, say) or leave an
        ``init=False`` field unset, and a pydantic model may hold private
        attributes.  Walking the fields alone would ignore that state and match
        two values that differ in it, or raise on the unset field; such a value
        is digested from its pickle as a whole instead.
        """
        value_type = type(value)
        tag = f"{value_type.__module__}.{value_type.__qualname__}"
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            names = [field.name for field in dataclasses.fields(value)]
            state = getattr(value, "__dict__", None)
            if ShapeGuard.is_dict(state) and not set(state).issubset(names):
                return ContentHasher._pickle_digest(value)
            try:
                # Framework code walking arbitrary dataclasses: the field names
                # are only known at runtime, so ``getattr`` is the read.
                field_values = [getattr(value, name) for name in names]
            except AttributeError:
                return ContentHasher._pickle_digest(value)
            fields = [
                [name, recurse(field_value)]
                for name, field_value in zip(names, field_values, strict=True)
            ]
            return {"__dataclass__": tag, "fields": fields}
        if isinstance(value, BaseModel):
            if value.__pydantic_private__:
                return ContentHasher._pickle_digest(value)
            return {"__model__": tag, "fields": recurse(dict(value))}
        return None

    @staticmethod
    def _pickle_digest(value: object) -> object:
        """Digest a leaf with no canonical form from its pickle.

        Protocol 5 hands large contiguous buffers (numpy arrays inside an
        estimator, say) to ``buffer_callback`` instead of copying them into
        the pickle stream; they are hashed in place, in the order pickle
        emitted them.

        Raises:
            UnhashableError: If ``value`` cannot be pickled.
        """
        buffers: list[pickle.PickleBuffer] = []
        try:
            body = pickle.dumps(value, protocol=5, buffer_callback=buffers.append)
        except Exception as exc:
            # Pickling runs arbitrary ``__reduce__`` code, so any exception
            # type can surface; every one means "no content form".
            raise UnhashableError(type_name=type(value).__name__) from exc
        digest = hashlib.sha256(body)
        for buffer in buffers:
            digest.update(buffer.raw())
        return {"__pickle__": {"type": type(value).__qualname__, "sha256": digest.hexdigest()}}
