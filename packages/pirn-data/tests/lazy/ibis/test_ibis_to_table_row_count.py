"""``IbisToTable`` counts rows in the engine instead of executing the expression to a frame.

These tests use a stand-in backend, so they run where no real Ibis backend is usable.
"""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import MagicMock

from pirn_data.lazy.ibis.ibis_table import IbisTable
from pirn_data.lazy.ibis.ibis_to_table import IbisToTable


class TestIbisToTableRowCount(unittest.IsolatedAsyncioTestCase):
    def _fixture(self) -> tuple[IbisToTable, IbisTable, MagicMock, Any]:
        count_expression = object()
        expression = MagicMock()
        expression.count.return_value = count_expression
        backend = MagicMock()
        backend.compile.return_value = "SELECT 1"
        backend.execute.return_value = 7
        batch = IbisTable(expression=expression, backend_name="fake")
        return IbisToTable.__new__(IbisToTable), batch, backend, count_expression

    async def test_without_a_target_only_the_count_is_executed(self) -> None:
        knot, batch, backend, count_expression = self._fixture()

        receipt = await knot.process(batch, backend, None, False)

        assert receipt.row_count == 7
        assert isinstance(receipt.row_count, int)
        backend.execute.assert_called_once_with(count_expression)

    async def test_with_a_target_the_table_is_created_then_counted(self) -> None:
        knot, batch, backend, count_expression = self._fixture()
        backend.list_tables.return_value = []

        receipt = await knot.process(batch, backend, "out", False)

        assert receipt.row_count == 7
        backend.create_table.assert_called_once_with("out", batch.expression)
        backend.execute.assert_called_once_with(count_expression)
