"""Tests for :class:`DaskExecutionReceipt`."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

pytestmark = pytest.mark.slow

from pirn_data.lazy.dask.dask_execution_receipt import (
    DaskExecutionReceipt,
)


class TestDaskExecutionReceipt:
    def test_minimal_construction(self) -> None:
        receipt = DaskExecutionReceipt(
            backend_name="dask",
            target_path=None,
            partitions_executed=4,
        )
        assert receipt.backend_name == "dask"
        assert receipt.target_path is None
        assert receipt.partitions_executed == 4
        assert receipt.row_count is None

    def test_with_optional_fields(self) -> None:
        now = datetime.now(UTC)
        receipt = DaskExecutionReceipt(
            backend_name="dask",
            target_path="/tmp/out.parquet",
            partitions_executed=2,
            row_count=100,
            executed_at=now,
        )
        assert receipt.target_path == "/tmp/out.parquet"
        assert receipt.row_count == 100
        assert receipt.executed_at == now

    def test_receipt_is_frozen(self) -> None:
        receipt = DaskExecutionReceipt(
            backend_name="dask",
            target_path=None,
            partitions_executed=1,
        )
        with pytest.raises(FrozenInstanceError):
            receipt.backend_name = "other"  # pyright: ignore[reportAttributeAccessIssue]  # frozen model: assignment must raise
