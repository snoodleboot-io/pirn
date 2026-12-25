"""Worker process for the two-interpreter declared-resource replay test (PIR-851).

Run as a script, never imported by the suite::

    python _declared_resource_replay_worker.py <record|replay> <workdir> <scenario> [...]

Each scenario builds one knot holding a connector literal over
``SQLiteHistory(<workdir>/<scenario>/h.db)`` and
``LocalDiskDataStore(<workdir>/<scenario>/values)``. ``record`` runs it and stores
the run id; ``replay`` loads that run in *this* process and runs the same graph
with ``replay=``. The worker prints one JSON object mapping each scenario to its
outcome. Every real execution appends a line to ``<workdir>/invocations.log``.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from pirn.backends.local_disk_data_store import LocalDiskDataStore
from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.connectors.connector_base import ConnectorBase
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.recording.replay_error import ReplayError
from pirn.recording.replay_session import ReplaySession
from pirn.security.credential_ref import CredentialRef
from pirn.tapestry import Tapestry


class WarehouseConnector(ConnectorBase):
    """A connector whose only configuration is the database it names."""

    def __init__(self, *, database: str, credential: CredentialRef | None = None) -> None:
        super().__init__(credential=credential)
        self.database = database


class CountRows(Knot):
    """Holds a connector as a literal and reports the rows it would count."""

    def __init__(self, *, connector: WarehouseConnector, **kwargs: Any) -> None:
        super().__init__(connector=connector, **kwargs)

    async def process(self, connector: WarehouseConnector, **_: Any) -> str:
        with Path(os.environ["PIRN_REPLAY_WORKDIR"], "invocations.log").open("a") as handle:
            handle.write("count_rows\n")
        return f"{connector.database}:42"


class ReplayWorker:
    """Build, record and replay one scenario per call."""

    def __init__(self, *, mode: str, workdir: Path) -> None:
        self._mode = mode
        self._workdir = workdir

    def _connector(self, scenario: str) -> WarehouseConnector:
        """The scenario's connector; the credential differs per process on purpose."""
        connector = WarehouseConnector(
            database="warehouse", credential=CredentialRef(secret=f"secret-for-{self._mode}")
        )
        if scenario == "declared":
            return connector.declare_identity("prod-db@v3")
        if scenario == "redeclared":
            return connector.declare_identity(
                "prod-db@v3" if self._mode == "record" else "prod-db@v4"
            )
        if scenario == "undeclared":
            return connector
        raise SystemExit(f"unknown scenario {scenario!r}")

    def build(self, scenario: str) -> Tapestry:
        scenario_dir = self._workdir / scenario
        scenario_dir.mkdir(parents=True, exist_ok=True)
        tapestry = Tapestry(
            history=SQLiteHistory(path=str(scenario_dir / "h.db")),
            data_store=LocalDiskDataStore(scenario_dir / "values", allow_unsigned=True),
        )
        with tapestry:
            CountRows(connector=self._connector(scenario), _config=KnotConfig(id="count"))
        return tapestry

    async def run(self, scenario: str) -> dict[str, Any]:
        tapestry = self.build(scenario)
        run_id_file = self._workdir / scenario / "run_id"
        if self._mode == "record":
            result = await tapestry.run(RunRequest())
            run_id_file.write_text(result.run_id)
            return {"outcome": "RECORDED", "output": result.outputs["count"]}
        session = await ReplaySession.from_history(
            history=tapestry.history, run_id=run_id_file.read_text()
        )
        try:
            result = await tapestry.run(RunRequest(), replay=session)
        except ReplayError as exc:
            return {"outcome": "REFUSED", "error": type(exc).__name__}
        return {"outcome": "SERVED", "output": result.outputs["count"]}


async def main(argv: list[str]) -> None:
    mode, workdir, *scenarios = argv
    worker = ReplayWorker(mode=mode, workdir=Path(workdir))
    summary = {scenario: await worker.run(scenario) for scenario in scenarios}
    print(json.dumps(summary))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
