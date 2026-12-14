"""``ValueRetentionMode`` — whether the engine keeps a knot's output in the ``DataStore``."""

from __future__ import annotations

from enum import StrEnum


class ValueRetentionMode(StrEnum):
    """What the engine does with a knot's successful output (PIR-885).

    Set per knot through ``KnotConfig.value_retention``.

    * ``STORE`` — put the output into the run's ``DataStore`` under its content
      hash, so a replay can serve it without running the knot.  The default,
      and the only behaviour before this setting existed.
    * ``RECOMPUTE`` — skip the ``DataStore`` write.  The lineage row still
      records the output's content hash, and marks the value as not stored
      (``KnotLineage.value_stored`` is ``False``).  A replay that finds no
      value under that hash re-executes the knot on its replayed inputs and
      checks the new output's hash against the recorded one: a match is
      served, a mismatch raises ``ReplayMismatchError``.

    ``RECOMPUTE`` trades replay time for storage.  It suits a knot whose
    output is large and cheap to rebuild from its inputs — a decoded array, a
    joined frame.  It is only sound for a *deterministic* knot: same inputs,
    same output, no side effect that must not repeat.  pirn has no
    determinism declaration to check that at construction, so the replay hash
    check is the guard; a nondeterministic knot set to ``RECOMPUTE`` records
    normally and fails loudly on replay rather than serving a different value.

    A store's own size ceiling (``DataStore`` ``max_value_bytes``) downgrades
    an oversize ``STORE`` output to the same recompute path, with the same
    replay check.
    """

    STORE = "store"
    RECOMPUTE = "recompute"
