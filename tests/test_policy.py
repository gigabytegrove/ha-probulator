"""Tests for maintenance and dependency status policy."""

import unittest

from _bootstrap import policy


def status(**overrides) -> str:
    values = {
        "monitoring_enabled": True,
        "maintenance": False,
        "underlying_status": "online",
        "dependency_status": None,
        "answering": True,
    }
    return policy.effective_status(**{**values, **overrides})


class StatusPolicyTests(unittest.TestCase):
    def test_upstream_maintenance_covers_targets_that_stop_answering(self) -> None:
        for underlying in ("offline", "degraded", "probing"):
            self.assertEqual(
                status(
                    underlying_status=underlying,
                    dependency_status="maintenance",
                    answering=False,
                ),
                "maintenance",
            )

    def test_answering_target_keeps_its_own_status(self) -> None:
        for upstream in ("offline", "dependency_offline", "maintenance", "disabled"):
            self.assertEqual(status(dependency_status=upstream), "online")
        self.assertEqual(
            status(underlying_status="degraded", dependency_status="offline"),
            "degraded",
        )

    def test_unavailable_upstream_explains_a_silent_target(self) -> None:
        for upstream in ("offline", "dependency_offline"):
            self.assertEqual(
                status(
                    underlying_status="offline",
                    dependency_status=upstream,
                    answering=False,
                ),
                "dependency_offline",
            )

    def test_disabled_upstream_does_not_hide_an_outage(self) -> None:
        self.assertEqual(
            status(
                underlying_status="offline",
                dependency_status="disabled",
                answering=False,
            ),
            "offline",
        )

    def test_own_controls_take_priority(self) -> None:
        self.assertEqual(status(monitoring_enabled=False, maintenance=True), "disabled")
        self.assertEqual(status(maintenance=True), "maintenance")


if __name__ == "__main__":
    unittest.main()
