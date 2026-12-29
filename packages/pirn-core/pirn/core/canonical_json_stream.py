"""``CanonicalJsonStream`` — a value's canonical JSON, streamed into a hash.

:class:`~pirn.core.content_hasher.ContentHasher` identifies a value by the
SHA-256 of its canonical JSON.  Building that JSON as one string first costs a
copy of the whole rendering (and, before this class existed, a recursive walk
that raised ``RecursionError`` on a value nested a few hundred levels deep,
aborting the run that produced it).  This class walks the value with an
explicit stack of container frames and writes the JSON in chunks straight into
the hash, so

* memory is bounded by the walk's depth and one flush buffer, not by the size
  of the rendering, and
* nesting depth is bounded only by memory, never by the interpreter's
  recursion limit.

The bytes written are exactly what ``json.dumps(canonical_form,
separators=(",", ":"))`` would produce for the canonical form
:meth:`ContentHasher._canonicalise` builds, so the two never disagree.

Containers are walked here; every other value is classified by the
``step`` callable the hasher passes in (:meth:`ContentHasher._step`), which
returns one of:

* ``("node", form)`` — a finished canonical form, written as JSON;
* ``("seq", items, by_content)`` — a sequence to walk;
* ``("map", value, keys, by_content)`` — a mapping to walk in ``keys`` order;
* ``("redirect", other, by_content)`` — canonicalise ``other`` instead;
* ``("wrap", head, key, inner, by_content, tail)`` — a JSON object of the
  already-canonical ``head`` pairs, then ``key`` → the canonical form of
  ``inner``, then the ``tail`` pairs.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from json.encoder import encode_basestring_ascii
from typing import Any, ClassVar


class CanonicalJsonStream:
    """Write one value's canonical JSON into a hash object, iteratively."""

    #: Buffered JSON pieces written to the hash at once.  Large enough that the
    #: per-``update`` overhead vanishes, small enough to bound the buffer.
    _flush_pieces: ClassVar[int] = 4096

    #: ``json.dumps`` separators of the canonical form: no whitespace.
    _separators: ClassVar[tuple[str, str]] = (",", ":")

    def __init__(
        self,
        sink: Callable[[bytes], object],
        step: Callable[[object, bool], tuple[Any, ...]],
        max_plain_int_bits: int,
    ) -> None:
        """Initialise the stream.

        Args:
            sink: Receives the JSON in UTF-8 chunks — a hash object's ``update``.
            step: Classifies one non-container value (see the module docstring).
            max_plain_int_bits: Widest ``int`` written as a plain JSON number.
        """
        self._sink = sink
        self._step = step
        self._max_bits = max_plain_int_bits
        self._out: list[str] = []
        # Containers on the current path, by identity: meeting one again is a
        # cycle, which no canonical form can describe.
        self._active: set[int] = set()

    def feed(self, value: object, by_content: bool) -> None:
        """Write ``value``'s canonical JSON into the sink.

        Raises:
            UnhashableError: If ``value`` holds a leaf with no canonical form.
            RecursionError: If ``value`` contains itself.  This is what the
                recursive walk raised for a cycle, and the hasher's fallbacks
                (a pickle digest, or "unhashable") handle it the same way.
        """
        stack: list[tuple[Iterator[tuple[object, bool]], int]] = []
        out = self._out
        self._value(value, by_content, stack)
        while stack:
            frame, container_id = stack[-1]
            child = next(frame, None)
            if child is None:
                stack.pop()
                self._active.discard(container_id)
                continue
            self._value(child[0], child[1], stack)
            if len(out) >= CanonicalJsonStream._flush_pieces:
                self._flush()
        self._flush()

    def _flush(self) -> None:
        if self._out:
            self._sink("".join(self._out).encode("utf-8"))
            self._out.clear()

    def _primitive(self, value: object) -> str | None:
        """JSON text of a primitive leaf, or ``None`` if ``value`` is not one."""
        if value is None:
            return "null"
        if value is True:
            return "true"
        if value is False:
            return "false"
        if isinstance(value, str):
            return encode_basestring_ascii(value)
        if isinstance(value, float):
            return CanonicalJsonStream._float_text(value)
        if isinstance(value, int):
            if value.bit_length() > self._max_bits:
                return '{"__bigint__":' + encode_basestring_ascii(hex(value)) + "}"
            return int.__repr__(value)
        return None

    @staticmethod
    def _float_text(value: float) -> str:
        """A float exactly as ``json.dumps`` writes it (``allow_nan=True``)."""
        if value != value:
            return "NaN"
        if value == float("inf"):
            return "Infinity"
        if value == float("-inf"):
            return "-Infinity"
        return float.__repr__(value)

    def _push(
        self,
        stack: list[tuple[Iterator[tuple[object, bool]], int]],
        frame: Iterator[tuple[object, bool]],
        container: object,
    ) -> None:
        """Push the frame walking ``container``; a container already on the path is a cycle."""
        container_id = id(container)
        if container_id in self._active:
            raise RecursionError(f"cyclic {type(container).__name__} has no canonical form")
        self._active.add(container_id)
        stack.append((frame, container_id))

    def _value(
        self,
        value: object,
        by_content: bool,
        stack: list[tuple[Iterator[tuple[object, bool]], int]],
    ) -> None:
        """Write a leaf, or push the frame that walks a container."""
        out = self._out
        while True:
            text = self._primitive(value)
            if text is not None:
                out.append(text)
                return
            value_type = type(value)
            if value_type is list or value_type is tuple:
                self._push(
                    stack, self._seq_frame(CanonicalJsonStream._as_seq(value), by_content), value
                )
                return
            if value_type is dict:
                mapping = CanonicalJsonStream._as_map(value)
                self._push(
                    stack,
                    self._map_frame(mapping, sorted(mapping.keys(), key=str), by_content),
                    value,
                )
                return
            step = self._step(value, by_content)
            kind = step[0]
            if kind == "node":
                out.append(json.dumps(step[1], separators=CanonicalJsonStream._separators))
                return
            if kind == "seq":
                self._push(stack, self._seq_frame(step[1], step[2]), step[1])
                return
            if kind == "map":
                self._push(stack, self._map_frame(step[1], step[2], step[3]), step[1])
                return
            if kind == "wrap":
                self._push(
                    stack, self._wrap_frame(step[1], step[2], step[3], step[4], step[5]), value
                )
                return
            # "redirect": canonicalise another value in this one's place.
            value, by_content = step[1], step[2]

    @staticmethod
    def _as_seq(value: object) -> Sequence[object]:
        """Narrow an exact ``list``/``tuple`` the caller has already type-checked."""
        if isinstance(value, (list, tuple)):
            return value  # pyright: ignore[reportUnknownVariableType]  # elements are arbitrary values
        raise TypeError(type(value).__name__)

    @staticmethod
    def _as_map(value: object) -> Mapping[Any, object]:
        """Narrow an exact ``dict`` the caller has already type-checked."""
        if isinstance(value, dict):
            return value  # pyright: ignore[reportUnknownVariableType]  # keys and values are arbitrary
        raise TypeError(type(value).__name__)

    def _seq_frame(
        self, items: Sequence[object], by_content: bool
    ) -> Iterator[tuple[object, bool]]:
        """Walk a sequence: write primitives inline, yield the rest to the loop."""
        out = self._out
        primitive = self._primitive
        flush_at = CanonicalJsonStream._flush_pieces
        out.append('{"__seq__":[')
        first = True
        for item in items:
            if first:
                first = False
            else:
                out.append(",")
            text = primitive(item)
            if text is None:
                yield (item, by_content)
            else:
                out.append(text)
                # A run of primitives never returns to the main loop, so the
                # buffer is bounded here too.
                if len(out) >= flush_at:
                    self._flush()
        out.append("]}")

    def _map_frame(
        self, mapping: Mapping[Any, object], keys: list[Any], by_content: bool
    ) -> Iterator[tuple[object, bool]]:
        """Walk a mapping as ``__map__`` pairs in ``keys`` order."""
        out = self._out
        primitive = self._primitive
        flush_at = CanonicalJsonStream._flush_pieces
        out.append('{"__map__":[')
        first = True
        for key in keys:
            out.append("[" if first else ",[")
            first = False
            text = primitive(key)
            if text is None:
                yield (key, by_content)
            else:
                out.append(text)
            out.append(",")
            item = mapping[key]
            text = primitive(item)
            if text is None:
                yield (item, by_content)
            else:
                out.append(text)
            out.append("]")
            if len(out) >= flush_at:
                self._flush()
        out.append("]}")

    def _wrap_frame(
        self,
        head: list[tuple[str, object]],
        key: str,
        inner: object,
        by_content: bool,
        tail: list[tuple[str, object]],
    ) -> Iterator[tuple[object, bool]]:
        """Write ``{head..., key: canonical(inner), tail...}``."""
        out = self._out
        dumps = json.dumps
        separators = CanonicalJsonStream._separators
        out.append("{")
        for name, form in head:
            out.append(encode_basestring_ascii(name) + ":" + dumps(form, separators=separators))
            out.append(",")
        out.append(encode_basestring_ascii(key) + ":")
        yield (inner, by_content)
        for name, form in tail:
            out.append(
                "," + encode_basestring_ascii(name) + ":" + dumps(form, separators=separators)
            )
        out.append("}")
