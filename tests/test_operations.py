"""Operational policy regression tests."""

import unittest
from datetime import UTC, datetime

import _bootstrap  # noqa: F401

from custom_components.ha_probulator.operations import (
    aggregate_services,
    normalize_operations,
    notification_transition,
    report_csv,
    scheduled_maintenance,
)


class OperationsTests(unittest.TestCase):
    def test_schedule_overnight(self):
        schedule = '{"timezone":"UTC","days":[1],"start":"22:00","end":"02:00"}'
        self.assertTrue(
            scheduled_maintenance(schedule, datetime(2026, 12, 14, 23, tzinfo=UTC))
        )
        self.assertTrue(
            scheduled_maintenance(schedule, datetime(2026, 12, 15, 1, tzinfo=UTC))
        )
        self.assertFalse(
            scheduled_maintenance(schedule, datetime(2026, 12, 15, 2, tzinfo=UTC))
        )
        self.assertTrue(normalize_operations({"maintenance_schedule": "{}"})[1])

    def test_critical(self):
        self.assertEqual(
            aggregate_services(
                [{"status": "online"}, {"status": "offline", "critical_service": False}]
            ),
            "degraded",
        )
        self.assertEqual(aggregate_services([{"status": "offline"}]), "offline")
        self.assertEqual(aggregate_services([{"status": "maintenance"}]), "unknown")

    def test_notifications(self):
        self.assertEqual(
            notification_transition("online", "offline", False, True), "offline"
        )
        self.assertIsNone(
            notification_transition("online", "dependency_offline", False, True)
        )
        self.assertEqual(
            notification_transition("offline", "online", True, True), "recovered"
        )
        self.assertEqual(
            notification_transition("offline", "online", True, False), "clear"
        )
        self.assertTrue(normalize_operations({"notify_action": "shell_command.bad"})[1])

    def test_csv(self):
        report = report_csv(
            [
                {
                    "name": "=formula",
                    "availability_windows": {"24h": {"availability": 100}},
                }
            ]
        )
        self.assertIn("'=formula,24h,100", report)
