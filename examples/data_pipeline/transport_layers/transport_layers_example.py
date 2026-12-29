"""Wiring and runner for the transport layers example.

Run with:
    uv run python -m examples.data_pipeline.transport_layers
"""

import secrets
import tempfile
from pathlib import Path
from typing import Any, ClassVar

from pirn.backends.signer import Signer
from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.core.run_result import RunResult
from pirn.core.transport.data_transport import DataTransport
from pirn.core.transport.dual_write_transport import DualWriteTransport
from pirn.core.transport.filesystem_transport import FilesystemTransport
from pirn.core.transport.inline_transport import InlineTransport
from pirn.tapestry import Tapestry

from examples.data_pipeline.transport_layers.knots import ingest, score, summarise
from examples.data_pipeline.transport_layers.report import Report


class TransportLayersExample:
    """Runs one ETL tapestry over inline, filesystem and dual-write transports."""

    _params: ClassVar[dict[str, Any]] = {
        "source_csv": (
            "id,name,revenue\n"
            "1,alpha,8200\n"
            "2,beta,3100\n"
            "3,gamma,9750\n"
            "4,delta,1400\n"
            "5,epsilon,5600\n"
        ),
        "score_field": "revenue",
        "threshold": 0.5,
    }

    @staticmethod
    def build_tapestry(
        history: SQLiteHistory | None = None, transport: DataTransport | None = None
    ) -> Tapestry:
        with Tapestry(history=history, transport=transport) as t:
            source_csv = Parameter("source_csv", str, _config=KnotConfig(id="source_csv"))
            score_field = Parameter("score_field", str, _config=KnotConfig(id="score_field"))
            threshold = Parameter("threshold", float, _config=KnotConfig(id="threshold"))

            raw = ingest(source_csv=source_csv, _config=KnotConfig(id="ingest"))
            scored = score(raw=raw, score_field=score_field, _config=KnotConfig(id="score"))
            summarise(scored=scored, threshold=threshold, _config=KnotConfig(id="summarise"))
        return t

    @classmethod
    async def run_inline(cls, history: SQLiteHistory) -> None:
        print("\n── InlineTransport (default) ──────────────────────────────────")
        t = cls.build_tapestry(history=history, transport=InlineTransport())
        result = await t.run(RunRequest(parameters=cls._params))
        cls._print_result(result, transport_label="inline (in-process memory)")

    @classmethod
    async def run_filesystem(cls, history, tmp_dir: Path) -> None:
        print("\n── FilesystemTransport ────────────────────────────────────────")
        # No base_dir: the transport keeps its files in a private 0700
        # directory of its own, which no other user can write to, so it needs
        # no signer.
        transport = FilesystemTransport(sweep_on_startup=True, min_free_gb=None)
        t = cls.build_tapestry(history=history, transport=transport)
        result = await t.run(RunRequest(parameters=cls._params))
        cls._print_result(result, transport_label=f"filesystem (private: {transport.base_dir})")

        # After end_run the per-run directory is cleaned up.  Demonstrate that
        # a second run with changed inputs re-executes correctly.
        params_changed = {**cls._params, "threshold": 0.8}
        result2 = await t.run(RunRequest(parameters=params_changed))
        report: Report = result2.outputs["summarise"]
        print(
            f"  Re-run (threshold=0.8): high={report.high_value_count}, low={report.low_value_count}"
        )

    @classmethod
    async def run_dual_write(cls, history, tmp_dir: Path) -> None:
        print("\n── DualWriteTransport (inline primary + filesystem mirror) ────")
        primary = InlineTransport()
        # An explicit base_dir may be shared, so the transport signs every file
        # and verifies it before unpickling.  Production loads the key with
        # Signer.from_env(); this demo's files live for one run, so a fresh
        # random key will do.
        mirror = FilesystemTransport(
            base_dir=tmp_dir / "dual_mirror",
            signer=Signer(secrets.token_bytes(32)),
            sweep_on_startup=False,
        )
        # mirror_errors="warn": a mirror failure logs a warning but does not
        # fail the run.  Use "raise" (default) in production.
        transport = DualWriteTransport(primary=primary, mirror=mirror, mirror_errors="warn")

        # Per-knot override: the heavy `score` output goes only through the
        # filesystem mirror for large-output scenarios; the lightweight report
        # uses the pipeline-level transport.
        t = cls.build_tapestry(history=history, transport=transport)
        result = await t.run(RunRequest(parameters=cls._params))
        cls._print_result(result, transport_label="dual (inline primary, filesystem mirror)")

        mirror_dir = tmp_dir / "dual_mirror"
        run_dirs = [d for d in mirror_dir.iterdir() if d.is_dir()] if mirror_dir.exists() else []
        print(f"  Mirror run directories on disk: {len(run_dirs)}")

    @classmethod
    def _print_result(cls, result: RunResult, *, transport_label: str) -> None:
        report: Report = result.outputs["summarise"]
        print(f"  Transport : {transport_label}")
        print(
            f"  Report    : high={report.high_value_count}, low={report.low_value_count}, "
            f"mean_score={report.mean_score}"
        )
        for rec in result.lineage:
            print(
                f"  {rec.knot_id:<12} outcome={rec.outcome:<8} "
                f"error_policy={rec.extra.get('error_policy', '—')}"
            )

    @classmethod
    async def main(cls) -> None:
        history = SQLiteHistory(path=str(Path(__file__).resolve().parents[2] / "pirn.db"))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            await cls.run_inline(history)
            await cls.run_filesystem(history, tmp_path)
            await cls.run_dual_write(history, tmp_path)
