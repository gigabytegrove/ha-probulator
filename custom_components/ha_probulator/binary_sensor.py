"""Binary sensors for HA Probulator."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DATA_MANAGER, DOMAIN, VERSION
from .coordinator import ProbulatorCoordinator
from .entity import ProbulatorEntity
from .runtime import ProbulatorRuntimeManager


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up reachability for one target."""
    coordinator: ProbulatorCoordinator = hass.data[DOMAIN][entry.entry_id]
    manager: ProbulatorRuntimeManager = hass.data[DOMAIN][DATA_MANAGER]
    async_add_entities(
        [
            ProbulatorReachableSensor(coordinator, entry),
            ProbulatorFlappingSensor(coordinator, entry),
        ]
    )
    manager.register_group_platform(
        "binary_sensor",
        entry.entry_id,
        async_add_entities,
        lambda group: ProbulatorGroupHealthSensor(manager, group),
    )
    entry.async_on_unload(
        lambda: manager.unregister_group_platform("binary_sensor", entry.entry_id)
    )


class ProbulatorReachableSensor(ProbulatorEntity, BinarySensorEntity):
    """Primary reachability entity and card data source."""

    _attr_translation_key = "reachable"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    # These change with every probe or repeat configuration. The dashboard cards
    # need them live, but storing each version would fill the recorder database.
    _unrecorded_attributes = frozenset(
        {
            "adaptive_polling",
            "attempts",
            "average_response_time_ms",
            "consecutive_failures",
            "consecutive_successes",
            "critical_latency_ms",
            "current_outage_duration_seconds",
            "current_scan_interval",
            "degraded_scan_interval",
            "dependency_target_id",
            "failed_probes",
            "failure_threshold",
            "flap_threshold",
            "flap_transitions",
            "flap_window",
            "host",
            "initial_stagger_seconds",
            "integration_version",
            "jitter_ms",
            "last_check",
            "last_failure",
            "last_outage_duration_seconds",
            "last_status_change",
            "last_success",
            "latency_history",
            "longest_outage_duration_seconds",
            "max_response_time_ms",
            "mean_outage_duration_seconds",
            "min_response_time_ms",
            "offline_scan_interval",
            "outage_count",
            "p95_response_time_ms",
            "port",
            "probe_cycle_ms",
            "probe_queue_wait_ms",
            "quality",
            "recovery_threshold",
            "response_time_ms",
            "retries",
            "retry_delay",
            "scan_interval",
            "stable_since",
            "success_rate",
            "successful_probes",
            "target",
            "timeout",
            "total_outage_duration_seconds",
            "total_probes",
            "warning_latency_ms",
            "window_samples",
        }
    )

    def __init__(self, coordinator: ProbulatorCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry, "reachable")

    @property
    def icon(self) -> str:
        """Return the configured target icon."""
        return self.coordinator.icon

    @property
    def is_on(self) -> bool | None:
        """Return debounced reachability."""
        if not self.coordinator.data.get("monitoring_enabled", True):
            return None
        return self.coordinator.data.get("reachable")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose card/automation-friendly variables."""
        data = self.coordinator.data

        def iso(key: str) -> str | None:
            value = data.get(key)
            return value.isoformat() if value is not None else None

        return {
            "probulator": True,
            "probulator_kind": "target",
            "integration_version": VERSION,
            "target_id": data.get("target_id"),
            "target_name": self._entry.title,
            "target": data.get("target"),
            "host": data.get("host"),
            "port": data.get("port"),
            "group": data.get("group"),
            "status": data.get("status"),
            "underlying_status": data.get("underlying_status"),
            "monitoring_enabled": data.get("monitoring_enabled"),
            "maintenance": data.get("maintenance"),
            "maintenance_until": iso("maintenance_until"),
            "dependency_target_id": data.get("dependency_target_id"),
            "dependency_name": data.get("dependency_name"),
            "dependency_status": data.get("dependency_status"),
            "quality": data.get("quality"),
            "flapping": data.get("flapping"),
            "flap_transitions": data.get("flap_transitions"),
            "flap_window": data.get("flap_window"),
            "flap_threshold": data.get("flap_threshold"),
            "response_time_ms": data.get("response_time_ms"),
            "average_response_time_ms": data.get("average_response_time_ms"),
            "p95_response_time_ms": data.get("p95_response_time_ms"),
            "jitter_ms": data.get("jitter_ms"),
            "min_response_time_ms": data.get("min_response_time_ms"),
            "max_response_time_ms": data.get("max_response_time_ms"),
            "success_rate": data.get("success_rate"),
            "window_samples": data.get("window_samples"),
            "consecutive_failures": data.get("consecutive_failures"),
            "consecutive_successes": data.get("consecutive_successes"),
            "total_probes": data.get("total_probes"),
            "successful_probes": data.get("successful_probes"),
            "failed_probes": data.get("failed_probes"),
            "last_check": iso("last_check"),
            "last_status_change": iso("last_status_change"),
            "last_success": iso("last_success"),
            "last_failure": iso("last_failure"),
            "outage_started": iso("outage_started"),
            "current_outage_duration_seconds": data.get(
                "current_outage_duration_seconds"
            ),
            "last_outage_duration_seconds": data.get("last_outage_duration_seconds"),
            "outage_count": data.get("outage_count"),
            "total_outage_duration_seconds": data.get("total_outage_duration_seconds"),
            "longest_outage_duration_seconds": data.get(
                "longest_outage_duration_seconds"
            ),
            "mean_outage_duration_seconds": data.get("mean_outage_duration_seconds"),
            "stable_since": iso("stable_since"),
            "last_error": data.get("last_error"),
            "attempts": data.get("attempts"),
            "scan_interval": data.get("scan_interval"),
            "current_scan_interval": data.get("current_scan_interval"),
            "adaptive_polling": data.get("adaptive_polling"),
            "degraded_scan_interval": data.get("degraded_scan_interval"),
            "offline_scan_interval": data.get("offline_scan_interval"),
            "timeout": data.get("timeout"),
            "retries": data.get("retries"),
            "retry_delay": data.get("retry_delay"),
            "initial_stagger_seconds": data.get("initial_stagger_seconds"),
            "probe_cycle_ms": data.get("probe_cycle_ms"),
            "probe_queue_wait_ms": data.get("probe_queue_wait_ms"),
            "failure_threshold": data.get("failure_threshold"),
            "recovery_threshold": data.get("recovery_threshold"),
            "warning_latency_ms": data.get("warning_latency_ms"),
            "critical_latency_ms": data.get("critical_latency_ms"),
            "latency_history": data.get("latency_history", []),
        }


class ProbulatorFlappingSensor(ProbulatorEntity, BinarySensorEntity):
    """Expose rapid success/failure transitions as a native condition."""

    _attr_translation_key = "flapping"
    _attr_icon = "mdi:pulse"

    def __init__(self, coordinator: ProbulatorCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry, "flapping")

    @property
    def is_on(self) -> bool:
        """Return whether the rolling sample window is flapping."""
        return bool(self.coordinator.data.get("flapping", False))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose the flap detector inputs."""
        data = self.coordinator.data
        return {
            "transitions": data.get("flap_transitions"),
            "window": data.get("flap_window"),
            "threshold": data.get("flap_threshold"),
        }


class ProbulatorGroupHealthSensor(BinarySensorEntity):
    """Aggregate health for one HA Probulator group."""

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_name = "Healthy"

    def __init__(self, manager: ProbulatorRuntimeManager, group: str) -> None:
        self._manager = manager
        self._group = group
        key = group.casefold()
        self._attr_unique_id = f"group:{key}:healthy"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"group:{key}")},
            name=f"HA Probulator · {group}",
            manufacturer="Gigabyte Grove",
            model="HA Probulator Group",
            sw_version=VERSION,
        )

    @property
    def available(self) -> bool:
        """Return whether the group still has loaded targets."""
        return self._manager.group_snapshot(self._group)["total_targets"] > 0

    @property
    def is_on(self) -> bool:
        """Return aggregate group health."""
        return bool(self._manager.group_snapshot(self._group)["healthy"])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose group status counts and aggregate metrics."""
        snapshot = self._manager.group_snapshot(self._group)
        return {
            "probulator": True,
            "probulator_kind": "group",
            "group": self._group,
            **snapshot,
        }
