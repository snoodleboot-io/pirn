"""``SqlConnector`` — provider-neutral interface for a SQL query backend.

:class:`~pirn_agents.tools.sql.sql_query_tool.SqlQueryTool` delegates to an
injected :class:`SqlConnector`, so no database driver is hard-wired. Concrete
connectors (stdlib sqlite, an async driver behind an extra, a test double)
implement :meth:`execute` and return ``(columns, rows)``.

Replay identity: a connector hashes by its per-instance identity token, so a
capability bound to it never replays in another process, until the operator
declares the database it reaches with
:meth:`~pirn.core.declarable_resource.DeclarableResource.declare_identity`
(``SqliteConnector(connection=c).declare_identity("prod-db@v3")``, PIR-851).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pirn.core.declarable_resource import DeclarableResource


class SqlConnector(DeclarableResource):
    """Interface every SQL query backend must satisfy."""

    async def execute(
        self,
        query: str,
        parameters: Sequence[Any] | None = None,
    ) -> tuple[Sequence[str], Sequence[Sequence[Any]]]:
        """Run ``query`` with optional bound ``parameters`` and return results.

        Returns:
            A ``(columns, rows)`` pair: ``columns`` is the ordered column-name
            sequence and ``rows`` is a sequence of row value sequences.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement execute()")
