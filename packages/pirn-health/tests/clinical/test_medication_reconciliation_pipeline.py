"""Unit tests for :class:`MedicationReconciliationPipeline`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_health.clinical.medication_reconciliation_pipeline import (
    MedicationReconciliationPipeline,
)

_CFG = KnotConfig(id="m")


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_sequence_drug_names(self) -> None:
        knot = MedicationReconciliationPipeline(drug_names=[], mapping={}, _config=_CFG)
        with self.assertRaisesRegex(TypeError, "drug_names"):
            await knot.process(drug_names=42, mapping={})  # pyright: ignore[reportArgumentType]  # scalar where a sequence is required on purpose

    async def test_rejects_non_mapping(self) -> None:
        knot = MedicationReconciliationPipeline(drug_names=[], mapping={}, _config=_CFG)
        with self.assertRaisesRegex(TypeError, "mapping"):
            await knot.process(drug_names=[], mapping=42)  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the mapping type check

    async def test_runs_inner_pipeline(self) -> None:
        with Tapestry() as t:
            MedicationReconciliationPipeline(
                drug_names=["aspirin", "aspirin"],
                mapping={"aspirin": "1191"},
                _config=_CFG,
            )
        result = await t.run(RunRequest())
        assert result.succeeded
