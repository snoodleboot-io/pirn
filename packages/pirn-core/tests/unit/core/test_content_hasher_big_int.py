"""Huge ints hash deterministically instead of raising (PIR-886 comment).

JSON renders an ``int`` in decimal, and CPython refuses a decimal conversion past
``sys.get_int_max_str_digits()`` digits, so ``ContentHasher.hash(10**5000)`` used
to raise ``ValueError`` from ``json.dumps``.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator

import pytest

from pirn.core.content_hasher import ContentHasher


@pytest.fixture
def lowest_digit_limit() -> Iterator[None]:
    """Run with the strictest decimal-conversion limit CPython accepts."""
    previous = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(640)
    try:
        yield
    finally:
        sys.set_int_max_str_digits(previous)


class TestBigInt:
    def test_an_int_past_the_digit_limit_hashes(self) -> None:
        # Arrange
        huge = 10**5000

        # Act
        digest = ContentHasher.hash(huge, strict=True)

        # Assert
        assert digest.startswith("sha256:")
        assert digest == ContentHasher.hash(10**5000)
        assert digest != ContentHasher.hash(10**5000 + 1)

    def test_sign_is_part_of_the_identity(self) -> None:
        assert ContentHasher.hash(10**5000) != ContentHasher.hash(-(10**5000))

    def test_a_tagged_int_cannot_collide_with_a_string(self) -> None:
        # Arrange — the tag carries the hex text; a str holding that text, or a
        # dict spelling the tag, must not hash alike.
        huge = 1 << 4000

        # Act / Assert
        assert ContentHasher.hash(huge) != ContentHasher.hash(hex(huge))
        assert ContentHasher.hash(huge) != ContentHasher.hash({"__bigint__": hex(huge)})

    def test_ordinary_ints_keep_their_plain_encoding(self) -> None:
        # The plain JSON number for anything up to 2000 bits: hashes recorded
        # before this change still match.
        assert ContentHasher._canonicalise((1 << 2000) - 1) == (1 << 2000) - 1
        assert ContentHasher._canonicalise(1 << 2000) == {"__bigint__": hex(1 << 2000)}

    @pytest.mark.usefixtures("lowest_digit_limit")
    def test_the_widest_plain_int_survives_the_strictest_digit_limit(self) -> None:
        widest_plain = (1 << 2000) - 1

        assert ContentHasher.hash(widest_plain, strict=True).startswith("sha256:")
        assert ContentHasher.hash(widest_plain + 1, strict=True).startswith("sha256:")

    def test_huge_ints_nested_in_containers_hash(self) -> None:
        assert ContentHasher.hash({"n": [10**5000]}) != ContentHasher.hash({"n": [10**5001]})
