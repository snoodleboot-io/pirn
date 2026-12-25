"""Base error for every way a replay can refuse to proceed."""

from __future__ import annotations

from pirn.exceptions.pirn_error import PirnError


class ReplayError(PirnError):
    """A replay could not serve a recorded outcome and refused to execute.

    Replay never falls back to live execution.  A run started in replay
    posture either serves every knot from the recording or raises: silently
    re-executing would turn a determinism guarantee into a coin flip, and the
    caller would have no way to tell which they got.

    The one sanctioned re-execution is a value the recording deliberately did
    not store (``ValueRetentionMode.RECOMPUTE``, or over the store's
    ``max_value_bytes``; PIR-885).  It is not a fallback: the row says so, and
    the recomputed output is served only if it hashes to the recorded output
    hash — otherwise ``ReplayMismatchError``.

    Subclasses distinguish *why* the recording could not be honoured —
    ``ReplayMismatchError`` when the recording does not describe this
    computation, ``ReplayValueUnavailableError`` when it does but the value
    itself is gone from the ``DataStore``.
    """
