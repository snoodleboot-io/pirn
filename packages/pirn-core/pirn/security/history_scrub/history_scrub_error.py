"""``HistoryScrubError`` — a history database could not be scrubbed."""

from __future__ import annotations

from pirn.exceptions.pirn_error import PirnError


class HistoryScrubError(PirnError):
    """Raised when the target is not a pirn history database.

    The scrubber refuses rather than guess: a database without the ``runs``
    and ``lineage`` tables a pirn ``RunHistory`` creates is not one it knows
    how to rewrite. Nothing has been changed when this is raised.

    Parameters
    ----------
    message:
        Human-readable reason.
    backend:
        The backend being scrubbed, e.g. ``"sqlite"``.
    """

    def __init__(self, message: str, *, backend: str) -> None:
        self.backend = backend
        super().__init__(message)
