from __future__ import annotations

from pirn.exceptions.pirn_error import PirnError


class DataLossError(PirnError, ValueError):
    """Raised when converting a payload would drop or corrupt part of its data.

    A file holds something the record shape cannot carry (a variable-length
    branch, an encrypted log record, bytes no decoder recognises), or a write
    was asked to leave part of its input behind. Raised instead of returning a
    partial result, which the caller could not tell apart from a complete one.

    Subclasses ``ValueError`` in addition to ``PirnError`` so existing
    ``except ValueError`` handlers around a format call keep working.
    """
