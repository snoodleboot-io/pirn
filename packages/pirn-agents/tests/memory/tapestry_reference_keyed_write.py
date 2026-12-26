"""The pre-PIR-904 ``KeyedLineageStore.put`` -- one ``Tapestry`` per write -- as a test oracle."""

from __future__ import annotations

from typing import Any

from pirn.backends.base.data_store import DataStore
from pirn.backends.base.run_history import RunHistory
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry


class TapestryReferenceKeyedWrite:
    """Writes ``value`` under ``identity`` by running a one-knot ``Tapestry``."""

    @staticmethod
    async def put(history: RunHistory, data_store: DataStore, identity: str, value: Any) -> None:
        with Tapestry(history=history, data_store=data_store) as tapestry:
            Parameter(identity, Any, default=value, _config=KnotConfig(id=identity))
            await tapestry.run(RunRequest())
