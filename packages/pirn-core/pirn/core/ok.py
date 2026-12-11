from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict

from pirn.core.content_hasher import ContentHasher

T = TypeVar("T")


class Ok(BaseModel, Generic[T]):
    """Successful knot output wrapping the computed value.

    The ``Ok`` variant of the ``Result`` union indicates that a knot's
    ``process()`` method completed without raising.  The wrapped ``value`` is
    the raw output before any downstream consumer receives it.

    Attributes:
        value: The output produced by the knot.
    """

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    value: T

    @property
    def is_ok(self) -> bool:
        return True

    @property
    def is_err(self) -> bool:
        return False

    @property
    def is_skipped(self) -> bool:
        return False

    def unwrap(self) -> T:
        return self.value

    def __pirn_canonical__(self) -> dict[str, str]:
        """Hash identity: the content hash of the wrapped value, tagged as ``Ok``.

        Without this hook an ``Ok`` hashed through its pydantic dump, which
        reduces an opaque ``value`` (a ``Payload``, an array) to its audit view
        or ``repr`` — so a ``RECEIVE_ERRORS`` child's input hash could not tell
        two different values apart (PIR-884).
        """
        return Ok.canonical_for(ContentHasher.hash(self.value))

    @staticmethod
    def canonical_for(value_hash: str) -> dict[str, str]:
        """The canonical form of an ``Ok`` whose value hashes to ``value_hash``.

        Lets a caller that already holds the value's hash (the engine's
        per-run hash cache) hash the ``Ok`` without hashing the value again.
        """
        return {"__ok__": value_hash}
