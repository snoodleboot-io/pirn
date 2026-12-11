from __future__ import annotations

import unittest

from pirn.exceptions.knot_registration_error import KnotRegistrationError
from pirn.exceptions.pirn_error import PirnError


class TestKnotRegistrationError(unittest.TestCase):
    def test_is_pirn_error(self) -> None:
        self.assertTrue(issubclass(KnotRegistrationError, PirnError))

    def test_message_names_the_knots(self) -> None:
        err = KnotRegistrationError(["a", "b"], [OSError("x"), OSError("y")])
        self.assertIn("'a'", str(err))
        self.assertIn("'b'", str(err))

    def test_exposes_knot_ids_and_failures(self) -> None:
        failures: list[BaseException] = [OSError("x")]
        err = KnotRegistrationError(["a"], failures)
        self.assertEqual(err.knot_ids, ["a"])
        self.assertEqual(err.failures, failures)
