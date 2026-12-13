import unittest
from datetime import UTC, datetime

import _bootstrap  # noqa: F401

from custom_components.ha_probulator.history import AvailabilityHistory


class HistoryTests(unittest.TestCase):
    def at(self, value):
        return datetime.fromtimestamp(1800000000 + value, UTC)

    def test_time_weighted(self):
        h = AvailabilityHistory()
        for time, state in [
            (0, "available"),
            (30, "offline"),
            (40, "offline"),
            (50, "available"),
            (90, "available"),
        ]:
            h.observe(self.at(time), state, maximum_gap=60)
        d = h.report(self.at(90))["24h"]
        self.assertEqual(d["offline_seconds"], 20)
        self.assertEqual(d["available_seconds"], 70)
        self.assertAlmostEqual(d["availability"], 77.7778, places=4)
        self.assertEqual(h.incident_report()[0]["observed_downtime"], 20)

    def test_restart_gap(self):
        h = AvailabilityHistory()
        h.observe(self.at(0), "offline", maximum_gap=60)
        h.observe(self.at(20), "offline", maximum_gap=60)
        h = AvailabilityHistory(h.dump())
        h.observe(self.at(1000), "offline", maximum_gap=60)
        h.observe(self.at(1020), "available", maximum_gap=60)
        self.assertEqual(h.report(self.at(1020))["24h"]["offline_seconds"], 40)
        i = h.incident_report()[0]
        self.assertTrue(i["uncertain"])
        self.assertEqual(i["observed_downtime"], 40)

    def test_planned(self):
        h = AvailabilityHistory()
        h.observe(self.at(0), "planned", maximum_gap=60)
        h.observe(self.at(20), "available", maximum_gap=60)
        h.observe(self.at(30), "available", maximum_gap=60)
        result = h.report(self.at(30))["24h"]
        self.assertEqual(result["planned_seconds"], 20)
        self.assertEqual(result["availability"], 100)
        self.assertEqual(result["unknown_seconds"], 86370)

    def test_stale_interval(self):
        h = AvailabilityHistory()
        h.observe(self.at(0), "available", maximum_gap=30)
        h.observe(self.at(100), "available", maximum_gap=30)
        self.assertIsNone(h.report(self.at(100))["24h"]["availability"])


if __name__ == "__main__":
    unittest.main()
