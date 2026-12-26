"""Wiring and runner for the lab_batch example.

Run with:
    uv run python -m examples.lab_batch.lab_batch
"""

import random
from pathlib import Path
from typing import ClassVar

from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.core.knot_config import KnotConfig
from pirn.core.map import Map
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from examples.lab_batch.lab_batch.batch_summary import BatchSummary
from examples.lab_batch.lab_batch.knots import analyse_sample, generate_report, summarise_batch
from examples.lab_batch.lab_batch.raw_sample import RawSample


class LabBatchExample:
    """Builds and runs the pathology batch tapestry over two sample batches."""

    _status_icon: ClassVar[dict[str, str]] = {"normal": "✓", "flagged": "⚠", "critical": "✗"}

    @staticmethod
    def build_tapestry(history: SQLiteHistory | None = None) -> Tapestry:
        with Tapestry(history=history) as t:
            batch = Parameter("batch", list, _config=KnotConfig(id="batch"))

            analysed = analyse_sample(sample=Map(batch), _config=KnotConfig(id="analyse"))
            reports = generate_report(analysed=Map(analysed), _config=KnotConfig(id="report"))
            summarise_batch(reports=reports, _config=KnotConfig(id="summary"))
        return t

    @staticmethod
    def _make_batch(seed: int, n: int) -> list[RawSample]:
        rng = random.Random(seed)
        samples = []
        for i in range(n):
            measurements = {
                "haemoglobin": rng.gauss(145, 20),
                "white_cells": rng.gauss(7.0, 2.5),
                "platelets": rng.gauss(260, 60),
                "creatinine": rng.gauss(82, 18),
                "glucose": rng.gauss(5.2, 1.4),
            }
            samples.append(
                RawSample(
                    sample_id=f"S{seed:02d}-{i + 1:03d}",
                    patient_id=f"P{rng.randint(1000, 9999)}",
                    collected_at="2026-04-30T07:00:00Z",
                    measurements={k: round(v, 2) for k, v in measurements.items()},
                )
            )
        return samples

    @staticmethod
    async def main() -> None:
        history = SQLiteHistory(path=str(Path(__file__).resolve().parents[2] / "pirn.db"))
        t = LabBatchExample.build_tapestry(history=history)

        morning_batch = LabBatchExample._make_batch(seed=1, n=8)
        afternoon_batch = LabBatchExample._make_batch(seed=2, n=5)

        # Morning run — 8 samples
        r1 = await t.run(RunRequest(parameters={"batch": morning_batch}))
        summary1: BatchSummary = r1.outputs["summary"]
        print(f"\n── Morning batch ({summary1.total} samples) ──")
        print(
            f"  normal={summary1.normal}  flagged={summary1.flagged}  critical={summary1.critical}"
        )
        for report in summary1.reports:
            icon = LabBatchExample._status_icon[report.status]
            print(f"  {icon} {report.sample_id}  {report.narrative[:70]}")

        # Afternoon run — 5 new samples
        r2 = await t.run(RunRequest(parameters={"batch": afternoon_batch}))
        summary2: BatchSummary = r2.outputs["summary"]
        print(f"\n── Afternoon batch ({summary2.total} samples) ──")
        print(
            f"  normal={summary2.normal}  flagged={summary2.flagged}  critical={summary2.critical}"
        )
        for report in summary2.reports:
            icon = LabBatchExample._status_icon[report.status]
            print(f"  {icon} {report.sample_id}  {report.narrative[:70]}")

        history.close()
