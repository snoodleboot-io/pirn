"""KnotSourceRecord — immutable, content-addressed snapshot of a knot's source code.

One ``KnotSourceRecord`` is stored per unique ``(source_text, pirn_version)`` pair.
The same record is shared across every lineage entry that came from identical code,
so the store never accumulates duplicates regardless of how many times a knot runs.

``KnotSourceRecord.from_knot`` handles
two knot shapes:
- ``@KnotFactory.knot``-decorated functions: the decorated function is recovered via
  ``process.__wrapped__`` and the ``@KnotFactory.knot`` line is prepended so the stored
  snippet is self-contained.
- Class-based knots (subclasses of ``Knot``): the full class definition is
  captured via ``inspect.getsource``.

Returns ``None`` when source is unavailable (compiled extensions, dynamic
``exec``-created classes, etc.) — callers must treat ``None`` as "source
not recorded" rather than an error.

The record is captured once per ``(knot class, pirn_version)`` and reused: the
engine asks for it for every knot on every run, and ``inspect.getsource`` on a
class re-reads and re-parses its whole module on Python 3.11/3.12 (PIR-904).  A
class's code cannot change after it is defined, so the first capture is the
answer for the life of the class.
"""

from __future__ import annotations

import hashlib
import inspect
import textwrap
import weakref
from typing import TYPE_CHECKING, ClassVar

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from pirn.core.knot import Knot


class KnotSourceRecord(BaseModel):
    """Immutable, content-addressed snapshot of a knot's source code.

    Attributes:
        source_hash: SHA-256 hex digest of ``source_text + pirn_version``.
            Used as the primary key in the backing store; guarantees that
            identical code at the same library version maps to exactly one row.
        source_text: Full source of the knot — either the class definition or
            the ``@KnotFactory.knot``-decorated function (decorator line included).
        knot_class: Fully-qualified class name at capture time, e.g.
            ``'my_pkg.knots.EnrichUser'``.
        pirn_version: Version of the pirn library at execution time, as
            returned by ``importlib.metadata``.
    """

    model_config = ConfigDict(frozen=True)

    source_hash: str
    source_text: str
    knot_class: str
    pirn_version: str

    # Per knot class, per ``pirn_version``: the record ``from_knot`` returned the
    # first time, ``None`` included.  Weak keys, so a class ``KnotFactory``
    # generates at run time does not outlive its last reference because of it.
    _captured: ClassVar[weakref.WeakKeyDictionary[type, dict[str, KnotSourceRecord | None]]] = (
        weakref.WeakKeyDictionary()
    )

    @classmethod
    def from_knot(cls, knot: Knot, pirn_version: str) -> KnotSourceRecord | None:
        """Extract the source code of *knot* and return an immutable record.

        Args:
            knot: A ``Knot`` instance whose source should be captured.
            pirn_version: The pirn library version string to embed in the record.

        Returns:
            A ``KnotSourceRecord``, or ``None`` if source is unavailable.
        """
        knot_cls = type(knot)
        by_version = cls._captured.setdefault(knot_cls, {})
        if pirn_version not in by_version:
            by_version[pirn_version] = cls._capture(knot_cls, pirn_version)
        return by_version[pirn_version]

    @classmethod
    def _capture(cls, knot_cls: type, pirn_version: str) -> KnotSourceRecord | None:
        """Read *knot_cls*'s source and build its record; ``None`` if unavailable."""
        try:
            process = getattr(knot_cls, "process", None)
            if process is not None and hasattr(process, "__wrapped__"):
                # @KnotFactory.knot-decorated function: getsource on the original function
                # already includes the @KnotFactory.knot decorator line as written in the
                # source file.
                source = inspect.getsource(process.__wrapped__)
            else:
                source = inspect.getsource(knot_cls)
        except (OSError, TypeError):
            return None

        source = textwrap.dedent(source)
        knot_class = f"{knot_cls.__module__}.{knot_cls.__qualname__}"
        source_hash = hashlib.sha256((source + pirn_version).encode()).hexdigest()

        return cls(
            source_hash=source_hash,
            source_text=source,
            knot_class=knot_class,
            pirn_version=pirn_version,
        )
