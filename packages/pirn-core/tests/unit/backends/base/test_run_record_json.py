"""``RunRecordJson`` — the audit-view JSON every history backend writes (PIR-878)."""

from __future__ import annotations

import asyncio
import base64
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import Enum
from pathlib import Path, PurePosixPath
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict, Field, computed_field, field_serializer

from pirn.backends.base.run_record_json import RunRecordJson
from pirn.core.knot_lineage import KnotLineage
from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.core.run_result import RunResult
from pirn.security.credential_ref import CredentialRef

_SECRET = "sk-live-TOPSECRET-878"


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


class _Ordinary(BaseModel):
    """Every pydantic serialisation feature a user model might lean on."""

    model_config = ConfigDict(serialize_by_alias=True)

    name: str = Field(serialization_alias="displayName")
    hidden: str = Field(default="TOPSECRET", exclude=True)
    wait: timedelta
    when: datetime
    colour: _Colour
    amount: Decimal
    ident: uuid.UUID
    where: PurePosixPath
    tags: list[str]

    @computed_field
    @property
    def shout(self) -> str:
        return self.name.upper()

    @field_serializer("tags")
    def _sorted_tags(self, tags: list[str]) -> list[str]:
        return sorted(tags)


class _Holder(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    anything: Any = None
    cred: CredentialRef | None = None


@dataclass
class _DataclassHolder:
    cred: Any


class _ExplodingSerializer(BaseModel):
    value: int

    @field_serializer("value")
    def _boom(self, value: int) -> int:
        raise RuntimeError("serialiser bug")


class _TypedText(BaseModel):
    text: str


def _qualified(kind: type) -> str:
    return f"{kind.__module__}.{kind.__qualname__}"


def _ordinary() -> _Ordinary:
    return _Ordinary(
        name="ann",
        wait=timedelta(seconds=5),
        when=datetime(2026, 12, 10, 9, 30, tzinfo=UTC),
        colour=_Colour.red,
        amount=Decimal("1.50"),
        ident=uuid.UUID(int=7),
        where=PurePosixPath("/data/x"),
        tags=["b", "a"],
    )


def _run(values: dict[str, Any], *, extra: dict[str, Any] | None = None) -> RunResult:
    """A run whose open field ``lineage[0].extra`` holds ``values``.

    ``RunResult.outputs`` is written as output hashes only (PIR-904), so the
    open-field rules are exercised through ``KnotLineage.extra``.
    """
    now = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
    return RunResult(
        run_id="r1",
        terminals_requested=["k"],
        outputs={},
        lineage=[
            KnotLineage(
                run_id="r1",
                knot_id="k",
                knot_class="m.K",
                knot_config_hash="c",
                output_hash="h",
                outcome="ok",
                dispatcher="LocalDispatcher",
                started_at=now,
                finished_at=now,
                extra={**values, **(extra or {})},
            )
        ],
        started_at=now,
        finished_at=now,
        dispatcher="LocalDispatcher",
    )


def _outputs_of(text: str) -> dict[str, Any]:
    return RunResult.model_validate_json(text).lineage[0].extra


def test_outputs_are_written_as_their_hashes_never_their_values() -> None:
    from pirn.core.run_outputs import RunOutputs

    run = _run({}).model_copy(
        update={
            "outputs": RunOutputs(hashes={"k": "sha256:abc"}, held={"k": CredentialRef(_SECRET)})
        }
    )
    text = RunRecordJson.dumps(run)
    assert _SECRET not in text
    back = RunResult.model_validate_json(text)
    assert back.outputs.output_hashes == {"k": "sha256:abc"}
    assert not back.outputs.is_held("k")


class TestOrdinaryValuesArePydantics:
    """For values with a JSON form, the bytes are exactly ``model_dump_json()``'s."""

    def test_an_ordinary_run_is_byte_identical_to_model_dump_json(self) -> None:
        run = _run(
            {
                "model": _ordinary(),
                "wait": timedelta(minutes=2),
                "when": datetime(2026, 1, 1, tzinfo=UTC),
                "colour": _Colour.red,
                "amount": Decimal("2.25"),
                "ident": uuid.UUID(int=1),
                "where": Path("/a/b"),
                "keys": {_Colour.red: 1, 2: "two", "x": None},
                "nan": float("nan"),
                "nested": [{"a": [1, 2.5, "s", True, None]}],
            },
            extra={"error_policy": "raise"},
        )
        assert RunRecordJson.dumps(run) == run.model_dump_json()

    def test_exclude_alias_computed_and_serialiser_are_honoured(self) -> None:
        written = _outputs_of(RunRecordJson.dumps(_run({"model": _ordinary()})))["model"]
        assert "hidden" not in written
        assert "TOPSECRET" not in json.dumps(written)
        assert written["displayName"] == "ann"
        assert written["shout"] == "ANN"
        assert written["tags"] == ["a", "b"]
        assert written["wait"] == "PT5S"
        assert written["when"] == "2026-12-10T09:30:00Z"

    def test_a_lineage_row_is_byte_identical_to_model_dump_json(self) -> None:
        row = _run({}).lineage[0]
        assert RunRecordJson.dumps(row) == row.model_dump_json()
        assert KnotLineage.model_validate_json(RunRecordJson.dumps(row)) == row

    def test_an_ordinary_record_is_passed_to_pydantic_untouched(self) -> None:
        # No copy is made when nothing needs rewriting (the cheap path).
        run = _run({"rows": [{"id": 1, "name": "a"}]})
        assert RunRecordJson._sanitize_model(run, set(), 0) is run  # pyright: ignore[reportPrivateUsage]  # pins the identity-preserving fast path


class TestOpenFieldRewrites:
    def test_opaque_value_is_tagged_with_its_audit_view(self) -> None:
        written = _outputs_of(RunRecordJson.dumps(_run({"k": _OpaqueRecord(secret="s3cr3t")})))
        assert written["k"] == {
            "__pirn_audit__": _qualified(_OpaqueRecord),
            "view": {"described": True},
        }

    def test_opaque_rule_wins_over_the_dataclass_rule(self) -> None:
        text = RunRecordJson.dumps(_run({"k": _OpaqueRecord(secret="s3cr3t")}))
        assert "s3cr3t" not in text

    def test_default_opaque_audit_view_is_an_identity_token(self) -> None:
        written = _outputs_of(RunRecordJson.dumps(_run({"k": _Opaque()})))["k"]
        assert written["__pirn_audit__"] == _qualified(_Opaque)
        assert written["view"].startswith("<_Opaque@")

    def test_bytes_are_base64_even_when_not_utf8(self) -> None:
        raw = b"\xff\xfe\x00"
        expected = {"__bytes_b64__": base64.b64encode(raw).decode("ascii")}
        written = _outputs_of(
            RunRecordJson.dumps(_run({"b": raw, "a": bytearray(raw), "m": memoryview(raw)}))
        )
        assert written == {"b": expected, "a": expected, "m": expected}

    def test_dataclass_holding_a_rewritten_value_becomes_its_fields(self) -> None:
        written = _outputs_of(RunRecordJson.dumps(_run({"d": _Plain(name="n", raw=b"\xff")})))
        assert written["d"] == {
            "name": "n",
            "raw": {"__bytes_b64__": base64.b64encode(b"\xff").decode("ascii")},
        }

    def test_unknown_value_is_described_never_written(self) -> None:
        text = RunRecordJson.dumps(_run({"u": _Unknown(), "a": _ArrayLike()}))
        assert "never written" not in text
        written = _outputs_of(text)
        assert written["u"] == {"__pirn_value__": _qualified(_Unknown)}
        assert written["a"] == {
            "__pirn_value__": _qualified(_ArrayLike),
            "shape": [2, 3],
            "dtype": "float32",
        }

    def test_a_pure_path_pydantic_does_not_know_is_its_str(self) -> None:
        written = _outputs_of(RunRecordJson.dumps(_run({"p": PurePosixPath("/a/b")})))
        assert written["p"] == "/a/b"

    def test_enum_keys_are_their_values_and_unknown_keys_are_named(self) -> None:
        written = _outputs_of(RunRecordJson.dumps(_run({"k": {_Colour.red: 1, _Unknown(): 2}})))
        assert written["k"] == {"r": 1, f"<{_qualified(_Unknown)}>": 2}

    def test_lineage_extra_is_an_open_field_too(self) -> None:
        text = RunRecordJson.dumps(_run({}, extra={"opaque": _Opaque()}))
        back = RunResult.model_validate_json(text)
        assert back.lineage[0].extra["opaque"]["__pirn_audit__"] == _qualified(_Opaque)

    def test_numpy_scalars_keep_their_value_and_arrays_are_described(self) -> None:
        np = pytest.importorskip("numpy")
        written = _outputs_of(
            RunRecordJson.dumps(
                _run(
                    {
                        "i": np.int64(3),
                        "b": np.bool_(True),
                        "f": np.float32(0.5),
                        "a": np.zeros((2, 3)),
                    }
                )
            )
        )
        assert written["i"] == 3
        assert written["b"] is True
        assert written["f"] == 0.5
        assert written["a"] == {
            "__pirn_value__": "numpy.ndarray",
            "shape": [2, 3],
            "dtype": "float64",
        }


class TestCredentialRefSecretIsNeverWritten:
    """``main`` wrote a CredentialRef's secret in plaintext (pydantic expanded the
    opaque dataclass field by field); see PIR-888 for existing databases."""

    @pytest.mark.parametrize(
        "outputs",
        [
            {"cred": CredentialRef(_SECRET)},
            {"model": _Holder(anything=CredentialRef(_SECRET))},
            {"model": _Holder(cred=CredentialRef(_SECRET))},
            {"dataclass": _DataclassHolder(cred=CredentialRef(_SECRET))},
            {"list": [{"deep": (CredentialRef(_SECRET),)}]},
        ],
        ids=["output", "model-any-field", "model-typed-field", "dataclass", "nested-containers"],
    )
    def test_secret_absent_from_the_written_record(self, outputs: dict[str, Any]) -> None:
        text = RunRecordJson.dumps(_run(outputs))
        assert _SECRET not in text
        assert "<redacted>" in text or "redacted" in text.lower()

    def test_secret_absent_from_lineage_extra(self) -> None:
        text = RunRecordJson.dumps(_run({}, extra={"cred": CredentialRef(_SECRET)}))
        assert _SECRET not in text


class TestNeverRaisesAndAlwaysReadsBack:
    def test_nul_is_written_as_literal_text(self) -> None:
        text = RunRecordJson.dumps(_run({"s": "a\x00b", "a\x00k": 1, "kept": "c\\u0000d"}))
        assert "\\u0000" not in text.replace("\\\\u0000", "")
        written = _outputs_of(text)
        assert written["s"] == "a\\u0000b"
        assert written["a\\u0000k"] == 1
        assert written["kept"] == "c\\u0000d"

    def test_nul_in_a_typed_field_is_escaped_too(self) -> None:
        row = _run({}).lineage[0].model_copy(update={"skip_reason": "x\x00y"})
        assert KnotLineage.model_validate_json(RunRecordJson.dumps(row)).skip_reason == "x\\u0000y"

    def test_an_int_too_wide_to_read_back_is_described(self) -> None:
        wide = 10**5000
        written = _outputs_of(RunRecordJson.dumps(_run({"n": wide, "ok": 10**100})))
        assert written["n"] == {"__pirn_value__": "builtins.int", "bits": wide.bit_length()}
        assert written["ok"] == 10**100

    def test_a_lone_surrogate_is_backslash_escaped(self) -> None:
        written = _outputs_of(RunRecordJson.dumps(_run({"s": "x\ud800y", "x\udfffk": 1})))
        assert written["s"] == "x\\ud800y"
        assert written["x\\udfffk"] == 1

    def test_a_lone_surrogate_in_a_typed_field_takes_the_walk(self) -> None:
        run = _run({"t": _TypedText(text="x\ud800y")})
        written = _outputs_of(RunRecordJson.dumps(run))
        assert written["t"] == {"text": "x\\ud800y"}

    def test_a_raising_serialiser_takes_the_walk_and_keeps_the_record(self) -> None:
        run = _run({"m": _ExplodingSerializer(value=1), "model": _ordinary()})
        back = RunResult.model_validate_json(RunRecordJson.dumps(run))
        assert back.lineage[0].output_hash == "h"
        written = back.lineage[0].extra
        assert written["m"] == {"value": 1}
        # The walk still honours exclude, aliases and computed fields.
        assert "hidden" not in written["model"]
        assert written["model"]["displayName"] == "ann"
        assert written["model"]["shout"] == "ANN"
        assert written["model"]["wait"] == "PT5S"

    def test_an_audit_view_that_raises_is_described_instead(self) -> None:
        written = _outputs_of(RunRecordJson.dumps(_run({"b": _BrokenAudit()})))
        assert written["b"] == {"__pirn_value__": _qualified(_BrokenAudit)}

    def test_a_shape_probe_that_raises_only_drops_the_shape(self) -> None:
        written = _outputs_of(RunRecordJson.dumps(_run({"e": _ExplodingShape()})))
        assert written["e"] == {"__pirn_value__": _qualified(_ExplodingShape)}

    def test_a_self_containing_container_is_cut_at_the_cycle(self) -> None:
        looped: list[Any] = [1, b"\xff"]
        looped.append(looped)
        written = _outputs_of(RunRecordJson.dumps(_run({"l": looped})))
        assert written["l"][2] == {"__pirn_value__": "builtins.list"}

    def test_nesting_past_max_depth_is_described(self) -> None:
        deep: list[Any] = [b"\xff"]
        cursor = deep
        for _ in range(RunRecordJson.max_depth + 10):
            inner: list[Any] = [b"\xff"]
            cursor.append(inner)
            cursor = inner
        text = RunRecordJson.dumps(_run({"d": deep}))
        assert '"__pirn_value__":"builtins.list"' in text
        RunResult.model_validate_json(text)

    def test_the_walk_encoder_handles_every_rule(self) -> None:
        encoded = RunRecordJson.encode(
            {
                "o": _OpaqueRecord(secret="s"),
                "c": _Colour.red,
                "t": timedelta(seconds=5),
                "n": float("inf"),
                "w": 10**5000,
                "s": "x\ud800",
                "u": _Unknown(),
                1: "int key",
            }
        )
        assert encoded["o"]["__pirn_audit__"] == _qualified(_OpaqueRecord)
        assert encoded["c"] == "r"
        assert encoded["t"] == "PT5S"
        assert encoded["n"] is None
        assert encoded["w"]["__pirn_value__"] == "builtins.int"
        assert encoded["s"] == "x\\ud800"
        assert encoded["u"] == {"__pirn_value__": _qualified(_Unknown)}
        assert encoded["1"] == "int key"


class TestOffLoop:
    def test_dumps_off_loop_matches_dumps(self) -> None:
        run = _run({"k": _Opaque(), "b": b"\xff"})
        records = [run, *run.lineage]
        assert asyncio.run(RunRecordJson.dumps_off_loop(records)) == [
            RunRecordJson.dumps(record) for record in records
        ]
