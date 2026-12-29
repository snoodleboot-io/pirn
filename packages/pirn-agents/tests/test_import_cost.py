"""Pins what makes `import pirn_agents` expensive, so it cannot grow unnoticed.

PIR-780 asked whether the eager ``Registry.fill_registry`` call in
``pirn_agents/__init__.py`` should be replaced by a manifest-driven fill,
on the theory that importing the 271-module ``specializations`` tree is what
costs ~1.2 s. Measurement refuted that. On this machine, against the tree at
the time of writing::

    import pirn (core) + sweet_tea only ............................  613 ms
    + walk & import all 779 pirn_agents modules, register nothing ...  750 ms
    + register 680 entries with an O(1) duplicate check .............  785 ms
    + register 680 entries as sweet_tea actually does .............. 2190 ms

So of the ~1.58 s the eager fill adds, importing the modules is ~0.14 s (9 %)
and building the ``Entry`` objects is ~0.04 s (2 %). The remaining ~1.40 s
(89 %) is ``Registry.register``'s duplicate check, ``new_entry not in
cls.__registry``: a linear scan of a list of pydantic models, run once per
registration, so quadratic in the size of the *global* registry. It is
quadratic across packages too — the registry is process-wide, so every domain
package pays for the entries the ones imported before it added.

A manifest would therefore buy back ~0.14 s of a ~2.2 s import while adding a
build step and a staleness risk; making the duplicate check O(1) upstream buys
~1.40 s and changes no design. The numbers are on PIR-780.

That upstream fix landed: sweet_tea 0.2.65 (SWE-6) indexes the dedupe instead
of scanning, and pirn-core now requires it. Measured on the same machine after
the bump::

    import pirn_agents ....................  2927 ms -> 836 ms
    import all seven domain packages ......  8450 ms -> 3519 ms
    Entry comparisons on a bare import ....  603 351 -> 0

So this module no longer bounds a known-quadratic cost; it pins the fix. The
comparison ceiling below is now a *linear* bound, which is what distinguishes
"the dedupe is indexed" from "the dedupe went back to scanning".

What this module guards, in consequence, is the *inputs* to that cost, all
measured structurally rather than on the clock (the benchmark suite is excluded
from the default gate precisely because wall-clock assertions are unreliable on
a loaded machine — see PIR-810/PIR-777):

* how many modules the eager fill imports,
* how many entries it registers — the term that used to get squared, and still
  drives the module walk,
* how many ``Entry`` comparisons the import performs in total, which must now
  stay linear in the entry count rather than quadratic.

The bounds are ceilings with headroom, not exact pins: they exist to catch a
step change, not to be rewritten every time a knot is added.

Distinct from ``test_import_dependency_closure``, which asserts *what* a bare
import may load. This asserts *how much*.
"""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from functools import lru_cache

# Ceilings, with roughly 25 % headroom over the values measured at the time of
# writing: 779 modules, 272 of them specializations; 1099 entries (419 from
# pirn-core, 680 from pirn_agents); 603 351 comparisons, which is exactly
# 1099 x 1098 / 2.
#
# ADR agents-speaks-core WS5b (control-flow vocabulary, part 2) raised
# _MAX_SPECIALIZATION_MODULES: converting a hand-rolled Python loop or an
# inline Source into a real LoopSubTapestry costs one new module per state
# value object / loop class / result-extractor knot (see
# specializations/self_ask, prompt_chaining, reflection, structured_output,
# multi_agent). Fresh measurement at the time of this change: 867 total
# modules, 344 specializations, 1305 entries, 0 comparisons -- all still
# comfortably inside every other ceiling; only specializations needed room.
_MAX_PIRN_AGENTS_MODULES = 975
_MAX_SPECIALIZATION_MODULES = 430
# PIR-869 moved every core module-level function onto a holder class (CLI
# classes, ConnectionConfigDecorator, AsyncCallable, SqliteMigrations, ...);
# each is one more registry entry. Measured 1379 after that change.
# PIR-874 made every value a knot hands back a ``Payload[Frame, Data]``: each of
# the 24 converted or wrapped types brought a ``<Name>Frame`` and, where the
# record itself had to stay a record, a payload class beside it. Measured 1402
# after that change; the comparison ceiling below did not move, which is the
# point — growth is linear now, not quadratic.
# PIR-874 again, closing the last four ratchets: net +1. ``ClaimSupport`` and
# ``ClaimSupportFrame`` replace ``ClaimVerification``'s bare bool, and the
# superseded ``ApprovalCheck`` placeholder is deleted. Measured 1403.
# PIR-878: net +2. Core's ``RunRecordJson`` (the audit-view JSON every history
# backend writes) and the sessions ``TurnValueUnavailableError``. Measured 1405.
# PIR-872 audit: net +2. Core's ``PendingRegistrations`` (holds a store's
# background register() writes) and ``KnotRegistrationError``.
# PIR-888: net +9, the nine classes of core's ``pirn.security.history_scrub``
# (the ``pirn-scrub-history`` tool that redacts CredentialRef secrets from
# histories written before PIR-878).
# PIR-884 / PIR-886: net +3, all in core. ``ArrayDigester`` and
# ``ColumnarCanonicaliser`` give arrays and dataframes a content hash, and
# ``RunValueHashes`` is the engine's per-run hash cache.
# Combined (1405 + 2 + 9 + 3): measured 1419.
# PIR-851: net +1, core's ``DeclarableResource`` (the operator-declared replay
# identity every live resource base inherits). Measured 1420.
# Core batch (PIR-853/854/885 and the run-context leftover): net +10, all in core.
# PIR-885 adds seven (``ValueRetentionMode``, ``ValuePersistence``, ``ValueCodec``,
# ``ReplayRecompute`` and the Arrow, polars and pandas frame serialisers); PIR-853
# adds ``HookedValueCollector`` and ``IdentityFieldPlan``; the run's commit moves
# to ``VcsCommitResolver``. Combined measured 1430. PIR-872 adds ``CodeResult`` and
# ``CodeResultFrame`` so ``CodeAgent`` reports ``tests_run=False`` as a real field:
# measured 1432. PIR-904 (core-engine performance): net +2, both in core.
# ``FanOutWindow`` starts a bounded fan-out's elements lazily and
# ``IdentityWeakMemo`` holds the per-config lineage hash caches: measured 1434.
# PIR-872 decision 9: net +1, ``DeltaWriteWindow``, which runs a document's delta
# store writes concurrently inside the caller's concurrency group: measured 1435.
# PIR-904 (core value retention): net +6, all in core. ``RunOutputs`` (the
# read-through ``RunResult.outputs``), ``OutputNotRetainedError``,
# ``CanonicalJsonStream`` (streamed, iterative hashing), ``ValueSizer`` (sizes
# without serialising), ``RunHeldValues`` and ``ReleasedValue`` (the engine's
# consumer counts): measured 1441.
# PIR-872 (reader data loss): +1 in core, ``DataLossError`` (content a
# file-format record cannot represent): measured 1442 (CI, py3.11).
# PIR-872 C12 (signed transport payloads): +5 in core. ``TransportEnvelope``
# (the signed frame every serialising transport writes), ``SerialisedValue``,
# ``TransportIntegrityError``, ``SigningRequirement`` (the signer-or-opt-out
# rule) and ``SignedCelerySerializer``: measured 1447 (local, py3.14).
_MAX_REGISTRY_ENTRIES = 1447

# Linear in the entry ceiling, not quadratic. sweet_tea >= 0.2.65 keys the
# duplicate check off a set, so a bare import performs *zero* Entry comparisons;
# the allowance exists only so an incidental comparison elsewhere does not fail
# the suite. Anything approaching n^2/2 (~945 000 at the entry ceiling) means the
# scan is back, whether by a sweet_tea regression or by an environment resolving
# an older release than pirn-core's floor. It also still catches a second filler:
# re-running fill_registry over an already-filled registry re-checks every entry.
_MAX_ENTRY_COMPARISONS = 2 * _MAX_REGISTRY_ENTRIES

# Sanity floors. A probe that observed nothing would make every ceiling above
# vacuous, and that failure mode is silent.
_MIN_PIRN_AGENTS_MODULES = 100
_MIN_REGISTRY_ENTRIES = 100

_PROBE = r"""
import json
import sys
import warnings

from sweet_tea.entry import Entry
from sweet_tea.registry import Registry

# Count how often two registry entries are compared. sweet_tea's duplicate
# check drives this; wrapping __eq__ observes it without assuming which
# container or algorithm does the checking.
_base_eq = Entry.__eq__
_comparisons = 0


def _counting_eq(self, other):
    global _comparisons
    _comparisons += 1
    return _base_eq(self, other)


Entry.__eq__ = _counting_eq

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    import pirn_agents  # noqa: F401

modules = [m for m in sys.modules if m.startswith("pirn_agents")]
print(json.dumps({
    "comparisons": _comparisons,
    "entries": len(Registry.entries()),
    "modules": len(modules),
    "specializations": len(
        [m for m in modules if m.startswith("pirn_agents.specializations")]
    ),
}))
"""


@lru_cache(maxsize=1)
def _probe() -> dict[str, int]:
    """Return the import-cost inputs measured in a fresh interpreter.

    A subprocess is required, not a convenience: this test module's own imports
    have already filled the registry and populated ``sys.modules``, so an
    in-process measurement would read zero for everything. Cached because the
    subprocess pays the very ~2 s import this module is about, and all four
    cases read the same measurement.
    """
    completed = subprocess.run(
        [sys.executable, "-c", _PROBE], capture_output=True, text=True, check=True
    )
    return json.loads(completed.stdout.strip().splitlines()[-1])


class TestImportCost(unittest.TestCase):
    def setUp(self) -> None:
        self.measured = _probe()

    def test_the_probe_actually_observes_the_import(self) -> None:
        # Guards the ceilings below: all of them pass trivially against zeros.
        assert self.measured["modules"] >= _MIN_PIRN_AGENTS_MODULES, self.measured
        assert self.measured["entries"] >= _MIN_REGISTRY_ENTRIES, self.measured
        assert self.measured["specializations"] > 0, self.measured

    def test_eager_fill_imports_a_bounded_number_of_modules(self) -> None:
        modules = self.measured["modules"]
        assert modules <= _MAX_PIRN_AGENTS_MODULES, (
            f"`import pirn_agents` now imports {modules} modules, over the "
            f"{_MAX_PIRN_AGENTS_MODULES} ceiling. Registry.fill_registry imports the "
            f"whole tree eagerly, so every module added anywhere under pirn_agents is "
            f"paid for by every user on every import. Raise the ceiling only with a "
            f"fresh measurement (PIR-780)."
        )
        specializations = self.measured["specializations"]
        assert specializations <= _MAX_SPECIALIZATION_MODULES, (
            f"the specializations tree grew to {specializations} modules, over the "
            f"{_MAX_SPECIALIZATION_MODULES} ceiling."
        )

    def test_eager_fill_registers_a_bounded_number_of_entries(self) -> None:
        # The term that gets squared. sweet_tea registers *every* class defined
        # in each visited module, not only Knot subclasses, so this grows faster
        # than the knot catalog does.
        entries = self.measured["entries"]
        assert entries <= _MAX_REGISTRY_ENTRIES, (
            f"`import pirn_agents` now fills the registry with {entries} entries, over "
            f"the {_MAX_REGISTRY_ENTRIES} ceiling. Registration cost is quadratic in "
            f"this number (PIR-780), so this is the number to watch, not the module "
            f"count."
        )

    def test_registration_does_not_get_more_quadratic(self) -> None:
        comparisons = self.measured["comparisons"]
        assert comparisons <= _MAX_ENTRY_COMPARISONS, (
            f"filling the registry now performs {comparisons} Entry comparisons, over "
            f"the {_MAX_ENTRY_COMPARISONS} ceiling — which is linear in the entry "
            f"count, so this says the duplicate check is no longer indexed. "
            f"sweet_tea < 0.2.65 checked for duplicates with `new_entry not in "
            f"cls.__registry`, a linear scan of pydantic models, making this n^2/2 in "
            f"the registry size and ~89 % of the import cost (SWE-6 / PIR-780). Check "
            f"that the resolved sweet_tea meets pirn-core's floor before assuming the "
            f"tree grew, and note that re-filling an already-filled registry also "
            f"re-checks every entry."
        )
