"""Operator-declared replay identity for live resources (PIR-851).

:class:`DeclarableResource` is the one mechanism every live resource shares: a
connector, store, backend, client, sandbox or provider hashes by its per-instance
token until the operator declares what it is, and by its class plus that declared
string afterwards. These tests pin the hash semantics, the validation that keeps a
secret out of the declaration, and that :class:`ConnectorBase` inherits it.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from typing import Any

import pytest

from pirn.connectors.connector_base import ConnectorBase
from pirn.core.content_hasher import ContentHasher
from pirn.core.declarable_resource import DeclarableResource
from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.exceptions.pirn_config_error import PirnConfigError
from pirn.security.credential_ref import CredentialRef

SENTINEL = "sk-PIR851-SENTINEL-SECRET"


class Warehouse(DeclarableResource):
    """A resource that never calls ``super().__init__``, like many real ones."""

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn


class Index(DeclarableResource):
    """Another resource kind, to check a declaration never crosses classes."""


class SummaryAudited(DeclarableResource):
    """A resource whose audit form is a per-class summary, like ``SimilarityIndex``."""

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {"size": 0}


@dataclass(frozen=True)
class FrozenResource(DeclarableResource):
    """A frozen dataclass resource; declaring must still work."""

    name: str


def test_an_undeclared_resource_canonicalises_to_its_identity_token() -> None:
    # Arrange
    resource = Warehouse("db-a")

    # Act
    canonical = resource.__pirn_canonical__()

    # Assert
    assert resource.declared_identity is None
    assert canonical == PirnOpaqueValue._pirn_audit_dict(resource)
    assert re.fullmatch(r"<Warehouse@[0-9a-f]{32}>", canonical)


def test_undeclared_resources_with_equal_configuration_hash_apart() -> None:
    # Arrange
    first, second = Warehouse("db-a"), Warehouse("db-a")

    # Act / Assert
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


def test_a_summary_audit_form_cannot_collapse_undeclared_resources() -> None:
    # Arrange — the audit forms are equal; the hash must not follow them.
    first, second = SummaryAudited(), SummaryAudited()
    assert first._pirn_audit_dict() == second._pirn_audit_dict()

    # Act / Assert
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


def test_the_declared_form_is_a_tagged_class_and_identity() -> None:
    # Arrange
    resource = Warehouse("db-a")

    # Act
    returned = resource.declare_identity("prod-db@v3")

    # Assert
    assert returned is resource
    assert resource.declared_identity == "prod-db@v3"
    assert resource.__pirn_canonical__() == {
        "__pirn_type__": "declared_resource",
        "resource": f"{__name__}.Warehouse",
        "identity": "prod-db@v3",
    }


def test_the_same_declared_identity_hashes_equal_whatever_the_configuration() -> None:
    # Arrange — the operator's claim is the identity; configuration is not read.
    first = Warehouse("db-a").declare_identity("prod-db@v3")
    second = Warehouse("db-b").declare_identity("prod-db@v3")

    # Act / Assert
    assert ContentHasher.hash(first) == ContentHasher.hash(second)


def test_different_declared_identities_hash_apart() -> None:
    # Arrange
    first = Warehouse("db-a").declare_identity("prod-db@v3")
    second = Warehouse("db-a").declare_identity("prod-db@v4")

    # Act / Assert
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


def test_one_identity_on_two_resource_classes_hashes_apart() -> None:
    # Arrange
    warehouse = Warehouse("db-a").declare_identity("shared@v1")
    index = Index().declare_identity("shared@v1")

    # Act / Assert
    assert ContentHasher.hash(warehouse) != ContentHasher.hash(index)


def test_a_declared_resource_hashes_differently_from_an_undeclared_one() -> None:
    # Arrange
    declared = Warehouse("db-a").declare_identity("prod-db@v3")
    undeclared = Warehouse("db-a")

    # Act / Assert
    assert ContentHasher.hash(declared) != ContentHasher.hash(undeclared)


def test_the_declared_form_is_hashed_inside_a_literal_mapping() -> None:
    # Arrange — config_values_hash hashes a dict of literals, not the bare value.
    first = {"warehouse": Warehouse("db-a").declare_identity("prod-db@v3")}
    second = {"warehouse": Warehouse("db-b").declare_identity("prod-db@v3")}

    # Act / Assert
    assert ContentHasher.hash(first) == ContentHasher.hash(second)


def test_redeclaring_the_same_identity_is_a_no_op() -> None:
    # Arrange
    resource = Warehouse("db-a").declare_identity("prod-db@v3")

    # Act
    resource.declare_identity("prod-db@v3")

    # Assert
    assert resource.declared_identity == "prod-db@v3"


def test_redeclaring_a_different_identity_raises_and_keeps_the_first() -> None:
    # Arrange
    resource = Warehouse("db-a").declare_identity("prod-db@v3")

    # Act / Assert
    with pytest.raises(PirnConfigError, match="already declared"):
        resource.declare_identity("prod-db@v4")
    assert resource.declared_identity == "prod-db@v3"


def test_a_non_string_identity_is_a_type_error() -> None:
    # Arrange
    resource = Warehouse("db-a")

    # Act / Assert
    with pytest.raises(TypeError, match="must be a str"):
        resource.declare_identity(3)  # pyright: ignore[reportArgumentType]  # the guard under test


@pytest.mark.parametrize(
    "identity",
    [
        "",
        "a" * 257,
        "prod db",
        "-leading-dash",
        "host=db password=x",
        "db;password=x",
        "https://api.example/v1?key=abc",
        "kb#fragment",
        "tab\there",
    ],
)
def test_a_malformed_identity_is_refused(identity: str) -> None:
    # Arrange
    resource = Warehouse("db-a")

    # Act / Assert
    with pytest.raises(PirnConfigError, match="declared identity must be"):
        resource.declare_identity(identity)
    assert resource.declared_identity is None


@pytest.mark.parametrize(
    "identity",
    [
        "postgresql://app:hunter2@db/prod",
        "postgresql://app@db/prod",
        "app:hunter2@db",
        "warehouse/app:hunter2@db",
    ],
)
def test_an_identity_shaped_like_userinfo_is_refused(identity: str) -> None:
    # Arrange
    resource = Warehouse("db-a")

    # Act / Assert
    with pytest.raises(PirnConfigError, match="userinfo"):
        resource.declare_identity(identity)


@pytest.mark.parametrize(
    "identity",
    [
        "prod-db@v3",
        "kb/handbook@2026-12",
        "postgresql://db.internal:5432/prod",
        "warehouse.prod+eu-west-1",
        "a" * 256,
    ],
)
def test_ordinary_names_are_accepted(identity: str) -> None:
    # Arrange
    resource = Warehouse("db-a")

    # Act
    resource.declare_identity(identity)

    # Assert
    assert resource.declared_identity == identity


def test_a_refused_identity_is_not_echoed_in_the_error() -> None:
    # Arrange — the rejected string may itself be the secret.
    resource = Warehouse("db-a")

    # Act
    with pytest.raises(PirnConfigError) as caught:
        resource.declare_identity(f"key={SENTINEL}")

    # Assert
    assert SENTINEL not in str(caught.value)


def test_a_frozen_dataclass_resource_can_be_declared() -> None:
    # Arrange
    resource = FrozenResource(name="a")

    # Act
    resource.declare_identity("frozen@v1")

    # Assert
    assert resource.declared_identity == "frozen@v1"
    assert ContentHasher.hash(resource) == ContentHasher.hash(
        FrozenResource(name="b").declare_identity("frozen@v1")
    )


def test_a_copy_of_a_declared_resource_carries_the_declaration() -> None:
    # Arrange — the claim is about what the resource is, and a copy is that too.
    resource = Warehouse("db-a").declare_identity("prod-db@v3")

    # Act
    duplicate = copy.copy(resource)

    # Assert
    assert duplicate.declared_identity == "prod-db@v3"
    assert ContentHasher.hash(duplicate) == ContentHasher.hash(resource)


def test_declaring_leaves_the_audit_form_unchanged() -> None:
    # Arrange
    resource = SummaryAudited()

    # Act
    resource.declare_identity("index@v1")

    # Assert
    assert resource._pirn_audit_dict() == {"size": 0}


# ------------------------------------------------------------------------ connectors


def test_a_connector_is_a_declarable_resource() -> None:
    # Arrange
    connector = ConnectorBase()

    # Act
    connector.declare_identity("backend@v1")

    # Assert
    assert isinstance(connector, DeclarableResource)
    assert connector.__pirn_canonical__()["identity"] == "backend@v1"


def test_a_connector_refuses_an_identity_containing_its_credential() -> None:
    # Arrange
    connector = ConnectorBase(credential=CredentialRef(secret=SENTINEL))

    # Act / Assert
    with pytest.raises(PirnConfigError, match="credential") as caught:
        connector.declare_identity(f"backend-{SENTINEL}")
    assert SENTINEL not in str(caught.value)
    assert connector.declared_identity is None


def test_a_short_credential_does_not_block_an_ordinary_name() -> None:
    # Arrange — a placeholder secret like "k" must not refuse "kb@v1".
    connector = ConnectorBase(credential=CredentialRef(secret="k"))

    # Act
    connector.declare_identity("kb@v1")

    # Assert
    assert connector.declared_identity == "kb@v1"


def test_a_declared_connector_carries_no_credential_and_survives_a_scrub() -> None:
    # Arrange
    connector = ConnectorBase(credential=CredentialRef(secret=SENTINEL))
    connector.declare_identity("backend@v1")
    before = ContentHasher.hash(connector)

    # Act
    connector._clear_credentials()

    # Assert
    assert SENTINEL not in json.dumps(connector.__pirn_canonical__())
    assert ContentHasher.hash(connector) == before
    assert connector._pirn_audit_dict() == {"connector": "ConnectorBase", "has_credential": False}
