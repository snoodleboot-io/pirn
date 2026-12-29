"""Unit tests for CredentialShapeRedactor — the scrub heuristic (PIR-888)."""

from __future__ import annotations

import json

import pytest

from pirn.backends.base.run_record_json import RunRecordJson
from pirn.security.credential_ref import CredentialRef
from pirn.security.history_scrub.credential_shape_redactor import CredentialShapeRedactor
from tests.unit.security.history_scrub.legacy_history_rows import LegacyHistoryRows


class TestHeuristic:
    @pytest.mark.parametrize(
        "value",
        [{"secret": "sk-1"}, {"secret": ""}, {"secret": "x" * 10_000}],
    )
    def test_matches_a_lone_string_secret(self, value: object) -> None:
        assert CredentialShapeRedactor.is_credential_shape(value)

    @pytest.mark.parametrize(
        "value",
        [
            {"secret": 1},
            {"secret": None},
            {"secret": ["sk"]},
            {"secret": {"secret": "sk"}},
            {"secret": "sk", "user": "u"},
            {"Secret": "sk"},
            {"token": "sk"},
            {},
            "sk",
            ["secret", "sk"],
            None,
        ],
    )
    def test_leaves_every_other_shape_alone(self, value: object) -> None:
        assert not CredentialShapeRedactor.is_credential_shape(value)

    def test_replacement_is_what_run_record_json_writes_today(self) -> None:
        written = json.loads(RunRecordJson.dumps(LegacyHistoryRows.leaky_run("r")))

        assert CredentialShapeRedactor.replacement() == written["lineage"][0]["extra"]["cred"]
        assert CredentialShapeRedactor.replacement() == RunRecordJson.encode(CredentialRef("x"))
        assert CredentialShapeRedactor.replacement() == LegacyHistoryRows.redacted

    def test_a_scrubbed_legacy_row_equals_a_row_recorded_after_the_fix(self) -> None:
        run = LegacyHistoryRows.leaky_run("r")
        legacy = json.loads(LegacyHistoryRows.pydantic_json(run))

        scrubbed, _ = CredentialShapeRedactor.redact(legacy)

        # A row recorded now carries output hashes, not values (PIR-904); every
        # other field of the scrubbed legacy row is exactly what it writes.
        current = json.loads(RunRecordJson.dumps(run))
        assert isinstance(scrubbed, dict)
        assert {k: v for k, v in scrubbed.items() if k != "outputs"} == {
            k: v for k, v in current.items() if k != "outputs"
        }

    def test_replacement_does_not_match_the_heuristic(self) -> None:
        assert not CredentialShapeRedactor.is_credential_shape(
            CredentialShapeRedactor.replacement()
        )


class TestRedact:
    def test_redacts_every_legacy_placement_and_reports_its_path(self) -> None:
        document = json.loads(LegacyHistoryRows.sqlite_json(LegacyHistoryRows.leaky_run("r1")))

        redacted, paths = CredentialShapeRedactor.redact(document)

        assert paths == list(LegacyHistoryRows.run_paths)
        assert isinstance(redacted, dict)
        LegacyHistoryRows.assert_scrubbed_run(redacted)
        assert LegacyHistoryRows.secret not in json.dumps(redacted)

    def test_duckdb_and_postgres_shape_redacts_the_same_paths(self) -> None:
        document = json.loads(LegacyHistoryRows.pydantic_json(LegacyHistoryRows.leaky_run("r1")))

        _, paths = CredentialShapeRedactor.redact(document)

        assert paths == list(LegacyHistoryRows.run_paths)

    def test_returns_the_same_object_when_nothing_matches(self) -> None:
        document = {"outputs": {"a": [1, {"b": "c"}], "secret": {"x": 1}}}

        redacted, paths = CredentialShapeRedactor.redact(document)

        assert redacted is document
        assert paths == []

    def test_does_not_mutate_its_input(self) -> None:
        document = {"outputs": {"cred": {"secret": "sk"}}}
        before = json.dumps(document)

        CredentialShapeRedactor.redact(document)

        assert json.dumps(document) == before

    def test_is_idempotent(self) -> None:
        document = json.loads(LegacyHistoryRows.sqlite_json(LegacyHistoryRows.leaky_run("r1")))

        once, _ = CredentialShapeRedactor.redact(document)
        twice, paths = CredentialShapeRedactor.redact(once)

        assert twice is once
        assert paths == []

    def test_a_credential_at_the_root_is_redacted(self) -> None:
        redacted, paths = CredentialShapeRedactor.redact({"secret": "sk"})

        assert paths == ["$"]
        assert redacted == LegacyHistoryRows.redacted

    def test_unusual_keys_are_quoted_in_the_path(self) -> None:
        document = {"outputs": {"my key": {"secret": "sk"}, "ü.x": [{"secret": "sk"}]}}

        _, paths = CredentialShapeRedactor.redact(document)

        assert paths == ['$.outputs["my key"]', '$.outputs["ü.x"][0]']
