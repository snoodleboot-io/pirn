"""``RunRecordJson`` — the audit-view JSON every history backend writes (PIR-878)."""

from __future__ import annotations

import base64
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from pathlib import PurePosixPath
from typing import Any

from pirn.backends.base.run_record_json import RunRecordJson
from pirn.core.knot_lineage import KnotLineage
from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.core.run_result import RunResult


@dataclass(frozen=True)
class _OpaqueRecord(PirnOpaqueValue):
    secret: str

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {"described": True}


class _Opaque(PirnOpaqueValue):
    pass


class _BrokenAudit(PirnOpaqueValue):
    def _pirn_audit_dict(self) -> Any:
        raise RuntimeError("cannot describe myself")


@dataclass
class _Plain:
    name: str
    raw: bytes


class _Colour(Enum):
    red = "r"


class _Unknown:
    def __init__(self) -> None:
        self.payload = "never written"


class _ArrayLike:
    shape = (2, 3)
    dtype = "float32"


class _ExplodingShape:
    @property
    def shape(self) -> tuple[int, ...]:
        raise RuntimeError("lazy plan would have to execute")


def _qualified(kind: type) -> str:
    return f"{kind.__module__}.{kind.__qualname__}"


class TestEncodingTable:
    def test_json_native_values_are_unchanged(self) -> None:
        value = {"a": [1, 2.5, "s", True, None], "b": {"c": 3}}
        assert RunRecordJson.encode(value) == value

    def test_tuples_and_sets_become_arrays(self) -> None:
        assert RunRecordJson.encode((1, 2)) == [1, 2]
        assert RunRecordJson.encode(frozenset({7})) == [7]

    def test_non_finite_floats_become_null(self) -> None:
        assert RunRecordJson.encode([float("nan"), float("inf")]) == [None, None]

    def test_opaque_value_is_tagged_with_its_audit_view(self) -> None:
        encoded = RunRecordJson.encode(_OpaqueRecord(secret="s3cr3t"))
        assert encoded == {"__pirn_audit__": _qualified(_OpaqueRecord), "view": {"described": True}}

    def test_opaque_rule_wins_over_the_dataclass_rule(self) -> None:
        # _OpaqueRecord is a dataclass; its fields must not be written.
        assert "s3cr3t" not in json.dumps(RunRecordJson.encode(_OpaqueRecord(secret="s3cr3t")))

    def test_default_opaque_audit_view_is_an_identity_token(self) -> None:
        encoded = RunRecordJson.encode(_Opaque())
        assert encoded["__pirn_audit__"] == _qualified(_Opaque)
        assert encoded["view"].startswith("<_Opaque@")

    def test_bytes_are_base64_even_when_not_utf8(self) -> None:
        raw = b"\xff\xfe\x00"
        expected = {"__bytes_b64__": base64.b64encode(raw).decode("ascii")}
        assert RunRecordJson.encode(raw) == expected
        assert RunRecordJson.encode(bytearray(raw)) == expected
        assert RunRecordJson.encode(memoryview(raw)) == expected

    def test_dates_are_isoformat(self) -> None:
        moment = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
        assert RunRecordJson.encode(moment) == moment.isoformat()
        assert RunRecordJson.encode(date(2026, 12, 10)) == "2026-12-10"

    def test_uuid_decimal_and_path_are_strings(self) -> None:
        ident = uuid.UUID(int=1)
        assert RunRecordJson.encode([ident, Decimal("1.50"), PurePosixPath("/a/b")]) == [
            str(ident),
            "1.50",
            "/a/b",
        ]

    def test_enum_is_its_value(self) -> None:
        assert RunRecordJson.encode(_Colour.red) == "r"

    def test_dataclass_fields_are_encoded_through_the_same_rules(self) -> None:
        assert RunRecordJson.encode(_Plain(name="n", raw=b"\xff")) == {
            "name": "n",
            "raw": {"__bytes_b64__": base64.b64encode(b"\xff").decode("ascii")},
        }

    def test_non_string_mapping_keys_become_strings(self) -> None:
        assert RunRecordJson.encode({1: "a", (2, 3): "b"}) == {"1": "a", "(2, 3)": "b"}

    def test_unknown_value_is_described_never_written(self) -> None:
        encoded = RunRecordJson.encode(_Unknown())
        assert encoded == {"__pirn_value__": _qualified(_Unknown)}
        assert "never written" not in json.dumps(encoded)

    def test_shape_and_dtype_are_added_when_present(self) -> None:
        assert RunRecordJson.encode(_ArrayLike()) == {
            "__pirn_value__": _qualified(_ArrayLike),
            "shape": [2, 3],
            "dtype": "float32",
        }


class TestNeverRaises:
    def test_an_audit_view_that_raises_is_described_instead(self) -> None:
        assert RunRecordJson.encode(_BrokenAudit()) == {"__pirn_value__": _qualified(_BrokenAudit)}

    def test_a_shape_probe_that_raises_only_drops_the_shape(self) -> None:
        assert RunRecordJson.encode(_ExplodingShape()) == {
            "__pirn_value__": _qualified(_ExplodingShape)
        }

    def test_a_self_containing_container_is_cut_at_the_cycle(self) -> None:
        looped: list[Any] = [1]
        looped.append(looped)
        assert RunRecordJson.encode(looped) == [1, {"__pirn_value__": "builtins.list"}]

    def test_nesting_past_max_depth_is_described(self) -> None:
        deep: list[Any] = []
        cursor = deep
        for _ in range(RunRecordJson.max_depth + 10):
            inner: list[Any] = []
            cursor.append(inner)
            cursor = inner
        # dumps succeeds and the tail is a descriptor rather than a RecursionError.
        assert '"__pirn_value__": "builtins.list"' in json.dumps(RunRecordJson.encode(deep))


class TestDumps:
    def _run(self, outputs: dict[str, Any]) -> RunResult:
        now = datetime.now(UTC)
        return RunResult(
            run_id="r1",
            terminals_requested=["k"],
            outputs=outputs,
            lineage=[
                KnotLineage(
                    run_id="r1",
                    knot_id="k",
                    knot_class="m.K",
                    knot_config_hash="c",
                    output_hash="h",
                    outcome="ok",
                    dispatcher="LocalDispatcher",
                    extra={"opaque": _Opaque()},
                )
            ],
            started_at=now,
            finished_at=now,
            dispatcher="LocalDispatcher",
        )

    def test_run_result_reads_back_through_model_validate_json(self) -> None:
        run = self._run({"k": _OpaqueRecord(secret="x"), "n": float("nan"), "b": b"\xff"})
        back = RunResult.model_validate_json(RunRecordJson.dumps(run))
        assert back.run_id == run.run_id
        assert back.started_at == run.started_at
        assert back.lineage[0].output_hash == "h"
        assert back.outputs["k"]["__pirn_audit__"] == _qualified(_OpaqueRecord)
        assert back.outputs["n"] is None
        assert back.lineage[0].extra["opaque"]["__pirn_audit__"] == _qualified(_Opaque)

    def test_lineage_row_reads_back_through_model_validate_json(self) -> None:
        row = self._run({}).lineage[0]
        back = KnotLineage.model_validate_json(RunRecordJson.dumps(row))
        assert back.model_dump(exclude={"extra"}) == row.model_dump(exclude={"extra"})

    def test_output_is_strict_json(self) -> None:
        text = RunRecordJson.dumps(self._run({"n": float("inf")}))
        assert "Infinity" not in text
        assert "NaN" not in text
