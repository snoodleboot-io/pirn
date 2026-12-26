"""Tests for :class:`ClaimSupport`."""

from __future__ import annotations

import unittest

from pirn.core.payload import Payload

from pirn_agents.specializations.guardrails.claim_support import ClaimSupport
from pirn_agents.specializations.guardrails.claim_support_frame import ClaimSupportFrame


class TestClaimSupport(unittest.TestCase):
    def test_is_payload_with_frame_metadata(self) -> None:
        support = ClaimSupport("c", [{"fact": "c"}], supported=True)
        assert isinstance(support, Payload)
        assert isinstance(support.metadata, ClaimSupportFrame)

    def test_frame_carries_the_given_verdict_and_hit_count(self) -> None:
        support = ClaimSupport("c", [{"fact": "a"}, {"fact": "b"}], supported=True)
        assert support.metadata.claim == "c"
        assert support.metadata.supported is True
        assert support.metadata.hit_count == 2

    def test_hits_alone_are_not_support(self) -> None:
        support = ClaimSupport("c", [{"fact": "a"}], supported=False)
        assert support.metadata.supported is False
        assert support.metadata.hit_count == 1

    def test_no_hits(self) -> None:
        support = ClaimSupport("c", [], supported=False)
        assert support.metadata.supported is False
        assert support.metadata.hit_count == 0
        assert support.data == ()

    def test_data_is_the_hits(self) -> None:
        assert ClaimSupport("c", [{"fact": "a"}], supported=True).data == ({"fact": "a"},)

    def test_audit_dict_has_both_halves_without_hit_contents(self) -> None:
        audit = ClaimSupport("c", [{"fact": "secret"}], supported=True)._pirn_audit_dict()
        assert audit["claim"] == "c"
        assert audit["supported"] is True
        assert audit["hit_count"] == 1
        assert "secret" not in repr(audit)

    def test_equality_is_structural(self) -> None:
        hit = [{"f": 1}]
        assert ClaimSupport("c", hit, supported=True) == ClaimSupport("c", hit, supported=True)
        assert ClaimSupport("c", hit, supported=True) != ClaimSupport("c", [], supported=False)
        assert ClaimSupport("c", hit, supported=True) != ClaimSupport("c", hit, supported=False)
