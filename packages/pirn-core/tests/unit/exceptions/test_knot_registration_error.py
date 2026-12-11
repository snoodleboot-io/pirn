from __future__ import annotations

import unittest

from pirn.exceptions.knot_registration_error import KnotRegistrationError
from pirn.exceptions.pirn_error import PirnError


class TestKnotRegistrationError(unittest.TestCase):
    def test_is_pirn_error(self) -> None:
        # Arrange / Act / Assert
        self.assertTrue(issubclass(KnotRegistrationError, PirnError))

    def test_message_names_the_failed_knots(self) -> None:
        # Arrange
        failures: list[BaseException] = [OSError("x"), OSError("y")]

        # Act
        err = KnotRegistrationError(["a", "b"], failures)

        # Assert
        self.assertIn("failed for knot(s) ['a', 'b']", str(err))
        self.assertNotIn("did not finish", str(err))

    def test_message_names_the_unfinished_knots(self) -> None:
        # Arrange / Act
        err = KnotRegistrationError(["a"], [OSError("x")], unfinished_knot_ids=["c"])

        # Assert
        self.assertIn("failed for knot(s) ['a']", str(err))
        self.assertIn("did not finish for knot(s) ['c']", str(err))

    def test_exposes_knot_ids_failures_and_unfinished(self) -> None:
        # Arrange
        failures: list[BaseException] = [OSError("x")]

        # Act
        err = KnotRegistrationError(["a"], failures, unfinished_knot_ids=["c"])

        # Assert
        self.assertEqual(err.knot_ids, ["a"])
        self.assertEqual(err.failures, failures)
        self.assertEqual(err.unfinished_knot_ids, ["c"])

    def test_unfinished_defaults_to_empty(self) -> None:
        # Arrange / Act
        err = KnotRegistrationError(["a"], [OSError("x")])

        # Assert
        self.assertEqual(err.unfinished_knot_ids, [])
