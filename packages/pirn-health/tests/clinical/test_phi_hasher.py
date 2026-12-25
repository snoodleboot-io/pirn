"""Unit tests for :class:`PhiHasher`."""

from __future__ import annotations

import hashlib
import hmac
import os
import unittest
from unittest import mock

from pirn_health.clinical.phi_hasher import PhiHasher


class TestHashIdentifier(unittest.TestCase):
    def test_stable_for_same_salt_and_value(self) -> None:
        assert PhiHasher.hash_identifier("seed", "P1") == PhiHasher.hash_identifier("seed", "P1")

    def test_differs_by_salt(self) -> None:
        assert PhiHasher.hash_identifier("seed-a", "P1") != PhiHasher.hash_identifier(
            "seed-b", "P1"
        )

    def test_differs_by_value(self) -> None:
        assert PhiHasher.hash_identifier("seed", "P1") != PhiHasher.hash_identifier("seed", "P2")

    def test_returns_sixteen_char_token(self) -> None:
        assert len(PhiHasher.hash_identifier("seed", "P1")) == 16


class TestLineagePseudonym(unittest.TestCase):
    """The pseudonym a PHI-bearing record shows in its audit view (PIR-899)."""

    _variable = "PIRN_HEALTH_PHI_SALT"

    def test_same_identifier_gives_the_same_pseudonym(self) -> None:
        assert PhiHasher.lineage_pseudonym("MRN-1") == PhiHasher.lineage_pseudonym("MRN-1")

    def test_two_identifiers_give_different_pseudonyms(self) -> None:
        assert PhiHasher.lineage_pseudonym("MRN-1") != PhiHasher.lineage_pseudonym("MRN-2")

    def test_it_is_not_a_plain_hash_of_the_identifier(self) -> None:
        # Arrange — a plain digest is recoverable by hashing candidate identifiers.
        plain = hashlib.sha256(b"MRN-1").hexdigest()

        # Act / Assert — with or without a configured key.
        with mock.patch.dict(os.environ, {self._variable: ""}):
            assert plain not in PhiHasher.lineage_pseudonym("MRN-1")
        with mock.patch.dict(os.environ, {self._variable: "deployment-key"}):
            assert plain not in PhiHasher.lineage_pseudonym("MRN-1")

    def test_a_configured_key_makes_it_reproducible_across_processes(self) -> None:
        # Arrange — what another process holding the same key would compute.
        expected = hmac.new(b"deployment-key", b"MRN-1", hashlib.sha256).hexdigest()

        # Act
        with mock.patch.dict(os.environ, {self._variable: "deployment-key"}):
            pseudonym = PhiHasher.lineage_pseudonym("MRN-1")

        # Assert
        assert pseudonym == f"hmac-sha256:{expected}"

    def test_different_keys_give_different_pseudonyms(self) -> None:
        with mock.patch.dict(os.environ, {self._variable: "key-a"}):
            first = PhiHasher.lineage_pseudonym("MRN-1")
        with mock.patch.dict(os.environ, {self._variable: "key-b"}):
            second = PhiHasher.lineage_pseudonym("MRN-1")

        assert first != second

    def test_without_a_key_it_warns_once_and_uses_a_random_process_key(self) -> None:
        # Arrange — as in a fresh process with nothing configured.
        with (
            mock.patch.dict(os.environ, {self._variable: ""}),
            mock.patch.object(PhiHasher, "_process_key", None),
            self.assertLogs("pirn_health.clinical.phi_hasher", level="WARNING") as logs,
        ):
            # Act
            first = PhiHasher.lineage_pseudonym("MRN-1")
            again = PhiHasher.lineage_pseudonym("MRN-1")

        # Assert
        assert first == again
        assert len(logs.records) == 1
        assert self._variable in logs.output[0]

    def test_two_processes_without_a_key_do_not_share_pseudonyms(self) -> None:
        with mock.patch.dict(os.environ, {self._variable: ""}):
            with mock.patch.object(PhiHasher, "_process_key", None):
                first = PhiHasher.lineage_pseudonym("MRN-1")
            with mock.patch.object(PhiHasher, "_process_key", None):
                second = PhiHasher.lineage_pseudonym("MRN-1")

        assert first != second
