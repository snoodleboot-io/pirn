"""Rows exactly as the history backends wrote them before PIR-878 (``17b3cad1``).

``SQLiteHistory`` wrote ``json.dumps(model.model_dump(mode="python"),
default=SQLiteHistory._json_default)``; DuckDB and Postgres wrote
``model.model_dump_json()``. Both expand a ``CredentialRef`` in an ``Any``
field to ``{"secret": "<raw>"}``. Reproduced against ``17b3cad1`` with the
same records; the encoders below are copies of the deleted code, so a test can
build a pre-fix database without checking out the old commit.
"""

from __future__ import annotations

import base64
import dataclasses
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, TypeAdapter

from pirn.core.knot_lineage import KnotLineage
from pirn.core.run_result import RunResult
from pirn.security.credential_ref import CredentialRef


class AnyHolder(BaseModel):
    """A user model with an open field."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    anything: Any = None


class TypedHolder(BaseModel):
    """A user model whose field is typed ``CredentialRef`` — always written redacted."""

    cred: CredentialRef


@dataclass
class Box:
    """A plain dataclass carrying a credential."""

    cred: Any


class LegacyHistoryRows:
    """Build ``RunResult``s holding credentials, and encode them the pre-fix way."""

    secret = "sk-PIR888-legacy-sentinel-7d1e0b"
    credential_tag = "pirn.security.credential_ref.CredentialRef"
    redacted: ClassVar[dict[str, str]] = {
        "__pirn_audit__": credential_tag,
        "view": "<CredentialRef:redacted>",
    }

    @staticmethod
    def _old_sqlite_default(obj: Any) -> Any:
        """``SQLiteHistory._json_default`` as deleted by ``f00b724b``."""
        if isinstance(obj, bytes):
            return {"__bytes_b64__": base64.b64encode(obj).decode()}
        if hasattr(obj, "isoformat"):
            return obj.isoformat()
        if hasattr(obj, "__dataclass_fields__"):
            return dataclasses.asdict(obj)
        raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")

    @staticmethod
    def _dump(model: BaseModel, mode: str) -> Any:
        """``model.model_dump(mode=mode)`` as it was when ``outputs`` was ``dict[str, Any]``.

        ``RunResult.outputs`` now serialises as output hashes (PIR-904); the
        legacy rows held the values themselves, dumped as an ``Any`` mapping.
        """
        if not isinstance(model, RunResult):
            return model.model_dump(mode=mode)
        values = {knot_id: model.outputs[knot_id] for knot_id in model.outputs}
        dumped = model.model_dump(mode=mode)
        dumped["outputs"] = TypeAdapter(dict[str, Any]).dump_python(values, mode=mode)
        return dumped

    @staticmethod
    def sqlite_json(model: BaseModel) -> str:
        """``SQLiteHistory._model_to_json`` as deleted by ``f00b724b``."""
        return json.dumps(
            LegacyHistoryRows._dump(model, "python"),
            default=LegacyHistoryRows._old_sqlite_default,
        )

    @staticmethod
    def pydantic_json(model: BaseModel) -> str:
        """What DuckDB and Postgres wrote before ``f00b724b``."""
        if not isinstance(model, RunResult):
            return model.model_dump_json()
        return json.dumps(
            LegacyHistoryRows._dump(model, "json"), separators=(",", ":"), ensure_ascii=False
        )

    @staticmethod
    def leaky_run(run_id: str, secret: str | None = None) -> RunResult:
        """A run with a credential in every place the old encoders leaked it,
        beside ordinary values the scrub must leave alone."""
        secret = LegacyHistoryRows.secret if secret is None else secret
        now = datetime(2026, 11, 1, 9, 30, tzinfo=UTC)
        lineage = KnotLineage(
            run_id=run_id,
            knot_id="fetch",
            knot_class="tests.Fetch",
            knot_config_hash="cfg",
            output_hash="sha256:out",
            outcome="ok",
            dispatcher="LocalDispatcher",
            started_at=now,
            finished_at=now,
            extra={"cred": CredentialRef(secret), "attempts": 2},
        )
        return RunResult(
            run_id=run_id,
            terminals_requested=["fetch"],
            outputs={
                "direct": CredentialRef(secret),
                "in_any_model": AnyHolder(anything=CredentialRef(secret)),
                "in_typed_model": TypedHolder(cred=CredentialRef(secret)),
                "in_dataclass": Box(cred=CredentialRef(secret)),
                "nested": {"a": [CredentialRef(secret), (CredentialRef(secret),)]},
                "count": 3,
                "ratio": 0.25,
                "text": "unicode ✓ stays",
                "not_a_credential_int": {"secret": 42},
                "not_a_credential_wide": {"secret": "kept", "other": 1},
            },
            lineage=[lineage],
            started_at=now,
            finished_at=now,
            dispatcher="LocalDispatcher",
        )

    @staticmethod
    def clean_run(run_id: str) -> RunResult:
        """A run with nothing to scrub."""
        now = datetime(2026, 11, 2, 9, 30, tzinfo=UTC)
        return RunResult(
            run_id=run_id,
            terminals_requested=["k"],
            outputs={"k": [1, 2, 3], "label": "plain"},
            started_at=now,
            finished_at=now,
            dispatcher="LocalDispatcher",
        )

    @staticmethod
    def runs() -> list[RunResult]:
        """Two leaky runs and a clean one: what every legacy database holds."""
        return [
            LegacyHistoryRows.leaky_run("run-a"),
            LegacyHistoryRows.leaky_run("run-b"),
            LegacyHistoryRows.clean_run("run-clean"),
        ]

    @staticmethod
    async def build_sqlite(path: Path) -> None:
        """A ``SQLiteHistory`` file whose payloads are in the pre-fix encoding.

        The current backend creates the schema and the other columns; each
        ``payload_json`` is then overwritten with what ``17b3cad1`` wrote.
        """
        from pirn.backends.sqlite.sqlite_history import SQLiteHistory

        history = SQLiteHistory(path=str(path))
        runs = LegacyHistoryRows.runs()
        for run in runs:
            await history.record_run(run)
        history._conn.close()
        with closing(sqlite3.connect(path)) as conn:
            for run in runs:
                conn.execute(
                    "UPDATE runs SET payload_json = ? WHERE run_id = ?",
                    (LegacyHistoryRows.sqlite_json(run), run.run_id),
                )
                for row in run.lineage:
                    conn.execute(
                        "UPDATE lineage SET payload_json = ? WHERE run_id = ? AND knot_id = ?",
                        (LegacyHistoryRows.sqlite_json(row), row.run_id, row.knot_id),
                    )
            conn.commit()

    @staticmethod
    async def build_duckdb(path: Path) -> None:
        """A ``DuckDBHistory`` file whose payloads are ``model_dump_json()``."""
        from pirn.backends.duckdb_history import DuckDBHistory

        history = DuckDBHistory(path=str(path))
        runs = LegacyHistoryRows.runs()
        for run in runs:
            await history.record_run(run)
        conn = history._conn
        for run in runs:
            conn.execute(
                "UPDATE runs SET payload_json = ? WHERE run_id = ?",
                [LegacyHistoryRows.pydantic_json(run), run.run_id],
            )
            for row in run.lineage:
                conn.execute(
                    "UPDATE lineage SET payload_json = ? WHERE run_id = ? AND knot_id = ?",
                    [LegacyHistoryRows.pydantic_json(row), row.run_id, row.knot_id],
                )
        conn.execute("CHECKPOINT")
        conn.close()

    @staticmethod
    async def build_postgres(pool: Any) -> None:
        """``PostgresHistory`` tables whose ``JSONB`` payloads are ``model_dump_json()``."""
        from pirn.backends.postgres.postgres_history import PostgresHistory

        history = PostgresHistory(pool=pool)
        runs = LegacyHistoryRows.runs()
        for run in runs:
            await history.record_run(run)
        async with pool.acquire() as conn:
            for run in runs:
                await conn.execute(
                    "UPDATE runs SET payload_json = $1::jsonb WHERE run_id = $2",
                    LegacyHistoryRows.pydantic_json(run),
                    run.run_id,
                )
                for row in run.lineage:
                    await conn.execute(
                        "UPDATE lineage SET payload_json = $1::jsonb "
                        "WHERE run_id = $2 AND knot_id = $3",
                        LegacyHistoryRows.pydantic_json(row),
                        row.run_id,
                        row.knot_id,
                    )

    #: Where a scrub of ``leaky_run`` must find a credential in the ``runs`` row.
    run_paths = (
        "$.outputs.direct",
        "$.outputs.in_any_model.anything",
        "$.outputs.in_dataclass.cred",
        "$.outputs.nested.a[0]",
        "$.outputs.nested.a[1][0]",
        "$.lineage[0].extra.cred",
    )
    #: ... and in the ``lineage`` row.
    lineage_paths = ("$.extra.cred",)

    @staticmethod
    def assert_scrubbed_run(document: dict[str, Any]) -> None:
        """``document`` is a scrubbed ``leaky_run`` payload: credentials redacted,
        everything else as it was."""
        outputs = document["outputs"]
        redacted = LegacyHistoryRows.redacted
        assert outputs["direct"] == redacted
        assert outputs["in_any_model"] == {"anything": redacted}
        assert outputs["in_typed_model"] == {"cred": "<CredentialRef:redacted>"}
        assert outputs["in_dataclass"] == {"cred": redacted}
        assert outputs["nested"] == {"a": [redacted, [redacted]]}
        assert outputs["count"] == 3
        assert outputs["ratio"] == 0.25
        assert outputs["text"] == "unicode ✓ stays"
        assert outputs["not_a_credential_int"] == {"secret": 42}
        assert outputs["not_a_credential_wide"] == {"secret": "kept", "other": 1}
        assert document["lineage"][0]["extra"] == {"cred": redacted, "attempts": 2}
        assert document["run_id"] and document["terminals_requested"] == ["fetch"]
