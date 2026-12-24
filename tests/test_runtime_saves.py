"""Save scheduling tests; these need the Home Assistant package."""

import importlib
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import _bootstrap  # noqa: F401


@unittest.skipUnless(
    importlib.util.find_spec("homeassistant"), "Home Assistant is not installed"
)
class SaveSchedulingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.runtime = importlib.import_module(
            "custom_components.ha_probulator.runtime"
        )
        self.now = 0.0
        self.scheduled: list[float] = []
        hass = SimpleNamespace(loop=SimpleNamespace(time=lambda: self.now))
        store = SimpleNamespace(
            async_delay_save=lambda _data, delay: self.scheduled.append(
                self.now + delay
            )
        )
        with patch.object(self.runtime, "Store", return_value=store):
            self.manager = self.runtime.ProbulatorRuntimeManager(hass)

    def test_frequent_probes_never_postpone_a_pending_save(self) -> None:
        for probe in range(100):
            self.now = float(probe)
            self.manager.persist_metrics("target", {"total_probes": probe + 1})
        self.assertEqual(
            self.scheduled, [float(self.runtime.METRICS_SAVE_DELAY_SECONDS)]
        )

    def test_control_change_brings_the_save_forward(self) -> None:
        self.manager.persist_metrics("target", {"total_probes": 1})
        self.now = 5.0
        self.manager._schedule_save()
        self.manager.persist_metrics("target", {"total_probes": 2})
        self.assertEqual(self.scheduled[-1], 5.0 + self.runtime.SAVE_DELAY_SECONDS)
        self.assertEqual(len(self.scheduled), 2)

    def test_missed_write_does_not_block_later_saves(self) -> None:
        self.manager.persist_metrics("target", {"total_probes": 1})
        self.now = self.runtime.METRICS_SAVE_DELAY_SECONDS + 1.0
        self.manager.persist_metrics("target", {"total_probes": 2})
        self.assertEqual(len(self.scheduled), 2)

    def test_saving_allows_the_next_save(self) -> None:
        self.manager.persist_metrics("target", {"total_probes": 1})
        payload = self.manager._data_to_save()
        self.assertEqual(payload["targets"]["target"]["total_probes"], 1)
        self.manager.persist_metrics("target", {"total_probes": 2})
        self.assertEqual(len(self.scheduled), 2)


if __name__ == "__main__":
    unittest.main()
