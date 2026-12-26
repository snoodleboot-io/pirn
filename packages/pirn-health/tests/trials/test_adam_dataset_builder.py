"""Unit tests for :class:`ADaMDatasetBuilder`."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.tapestry import Tapestry

from pirn_health.trials.adam_dataset_builder import ADaMDatasetBuilder
from pirn_health.types.clinical_trial_record import ClinicalTrialRecord

_CFG = KnotConfig(id="b")
_RECORDS: tuple[ClinicalTrialRecord, ...] = (
    ClinicalTrialRecord(
        trial_id="T-1",
        subject_id="S-1",
        visit_number=2,
        observed_at=datetime(2026, 4, 1, tzinfo=UTC),
    ),
)
_DERIVATIONS = {"AVISITN": "visit_number"}


def _make_knot() -> ADaMDatasetBuilder:
    with Tapestry():
        src = Parameter("rec", tuple, default=_RECORDS, _config=KnotConfig(id="rec"))
        return ADaMDatasetBuilder(
            records=src,
            target_dataset="ADSL",
            derivations=_DERIVATIONS,
            _config=_CFG,
        )


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_empty_target_dataset(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(ValueError, "target_dataset"):
            await knot.process(records=_RECORDS, target_dataset="", derivations=_DERIVATIONS)

    async def test_rejects_empty_derivations(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(ValueError, "derivations"):
            await knot.process(records=_RECORDS, target_dataset="ADSL", derivations={})

    async def test_rejects_non_string_derivation_value(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(ValueError, "derivation values"):
            await knot.process(records=_RECORDS, target_dataset="ADSL", derivations={"AVISITN": 42})  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the string type check

    async def test_emits_rows_with_derivations(self) -> None:
        knot = _make_knot()
        out = await knot.process(records=_RECORDS, target_dataset="ADSL", derivations=_DERIVATIONS)
        assert isinstance(out, tuple)
        assert len(out) == 1
        assert out[0]["trial_id"] == "T-1"
        assert out[0]["subject_id"] == "S-1"
        assert out[0]["AVISITN"] == 2
