"""Data coordinator for HA Probulator."""

from __future__ import annotations

import asyncio
import logging
import zlib
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CONF_ADAPTIVE_POLLING,
    CONF_CRITICAL_LATENCY,
    CONF_DEGRADED_SCAN_INTERVAL,
    CONF_DEPENDENCY_TARGET_ID,
    CONF_FAILURE_THRESHOLD,
    CONF_FLAP_THRESHOLD,
    CONF_FLAP_WINDOW,
    CONF_GROUP,
    CONF_ICON,
    CONF_OFFLINE_SCAN_INTERVAL,
    CONF_RECOVERY_THRESHOLD,
    CONF_RETRIES,
    CONF_RETRY_DELAY,
    CONF_SCAN_INTERVAL,
    CONF_STATISTICS_WINDOW,
    CONF_TARGET_ID,
    CONF_TIMEOUT,
    CONF_WARNING_LATENCY,
    DEFAULT_ADAPTIVE_POLLING,
    DEFAULT_CRITICAL_LATENCY,
    DEFAULT_DEGRADED_SCAN_INTERVAL,
    DEFAULT_DEPENDENCY_TARGET_ID,
    DEFAULT_FAILURE_THRESHOLD,
    DEFAULT_FLAP_THRESHOLD,
    DEFAULT_FLAP_WINDOW,
    DEFAULT_GROUP,
    DEFAULT_ICON,
    DEFAULT_OFFLINE_SCAN_INTERVAL,
    DEFAULT_RECOVERY_THRESHOLD,
    DEFAULT_RETRIES,
    DEFAULT_RETRY_DELAY,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STATISTICS_WINDOW,
    DEFAULT_TIMEOUT,
    DEFAULT_WARNING_LATENCY,
    EVENT_STATUS_CHANGED,
    NAME,
)
from .history import AvailabilityHistory
from .metrics import ProbeMetrics
from .operations import notification_transition, scheduled_maintenance
from .probe import ProbeSample, async_tcp_probe
from .protocols import async_protocol_probe
from .runtime import ProbulatorRuntimeManager
from .validation import format_target, safe_retries_for_budget

_LOGGER = logging.getLogger(__name__)

_BLOCKING_DEPENDENCY_STATUSES = {"offline", "dependency_offline", "disabled"}


class ProbulatorCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinate one monitored target."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        manager: ProbulatorRuntimeManager,
    ) -> None:
        self.entry = entry
        self.manager = manager
        self.target_id = str(entry.data.get(CONF_TARGET_ID, entry.entry_id))
        self.host = str(entry.data[CONF_HOST])
        self.port = int(entry.data[CONF_PORT])
        self.probe_options = dict(entry.options)
        self.probe_type = str(entry.options.get("probe_type", "tcp"))
        self.history = AvailabilityHistory(
            manager.restore_history(self.target_id),
            retention_days=int(entry.options.get("history_retention_days", 365)),
        )
        self._history_report_at = 0.0
        self._history_report: dict[str, Any] = {}
        self.group = str(entry.options.get(CONF_GROUP, DEFAULT_GROUP)).strip()
        self.icon = (
            str(entry.options.get(CONF_ICON, DEFAULT_ICON)).strip() or DEFAULT_ICON
        )
        self.dependency_target_id = str(
            entry.options.get(
                CONF_DEPENDENCY_TARGET_ID,
                DEFAULT_DEPENDENCY_TARGET_ID,
            )
            or ""
        ).strip()
        self.timeout = float(entry.options.get(CONF_TIMEOUT, DEFAULT_TIMEOUT))
        configured_retries = int(entry.options.get(CONF_RETRIES, DEFAULT_RETRIES))
        self.retry_delay = float(
            entry.options.get(CONF_RETRY_DELAY, DEFAULT_RETRY_DELAY)
        )
        self.retries = safe_retries_for_budget(
            timeout=self.timeout,
            retries=configured_retries,
            retry_delay=self.retry_delay,
        )
        if self.retries != configured_retries:
            _LOGGER.warning(
                "Reduced HA Probulator retry count from %s to %s because the stored "
                "configuration exceeds the 60-second probe-cycle safety budget",
                configured_retries,
                self.retries,
            )

        self.base_scan_interval = int(
            entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        self.adaptive_polling = bool(
            entry.options.get(CONF_ADAPTIVE_POLLING, DEFAULT_ADAPTIVE_POLLING)
        )
        self.degraded_scan_interval = int(
            entry.options.get(
                CONF_DEGRADED_SCAN_INTERVAL,
                DEFAULT_DEGRADED_SCAN_INTERVAL,
            )
        )
        self.offline_scan_interval = int(
            entry.options.get(
                CONF_OFFLINE_SCAN_INTERVAL,
                DEFAULT_OFFLINE_SCAN_INTERVAL,
            )
        )
        self._has_update = False
        self._last_effective_status = "probing"
        self._initial_stagger_done = False
        self.initial_stagger_seconds = (
            zlib.crc32(self.target_id.encode("utf-8")) % 2000
        ) / 1000.0

        self.metrics = ProbeMetrics(
            window_size=int(
                entry.options.get(CONF_STATISTICS_WINDOW, DEFAULT_STATISTICS_WINDOW)
            ),
            failure_threshold=int(
                entry.options.get(CONF_FAILURE_THRESHOLD, DEFAULT_FAILURE_THRESHOLD)
            ),
            recovery_threshold=int(
                entry.options.get(CONF_RECOVERY_THRESHOLD, DEFAULT_RECOVERY_THRESHOLD)
            ),
            warning_latency_ms=float(
                entry.options.get(CONF_WARNING_LATENCY, DEFAULT_WARNING_LATENCY)
            ),
            critical_latency_ms=float(
                entry.options.get(CONF_CRITICAL_LATENCY, DEFAULT_CRITICAL_LATENCY)
            ),
            flap_window=int(entry.options.get(CONF_FLAP_WINDOW, DEFAULT_FLAP_WINDOW)),
            flap_threshold=int(
                entry.options.get(CONF_FLAP_THRESHOLD, DEFAULT_FLAP_THRESHOLD)
            ),
        )
        self.metrics.restore_persistent(manager.restore_metrics(self.target_id))

        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{NAME}: {entry.title}",
            update_interval=timedelta(seconds=self.base_scan_interval),
        )

    def _adaptive_interval(self, underlying_status: str) -> int:
        """Choose a polling interval based on current target health."""
        if not self.adaptive_polling:
            return self.base_scan_interval
        if underlying_status in {"degraded", "unstable", "probing"}:
            return min(self.base_scan_interval, self.degraded_scan_interval)
        if underlying_status == "offline":
            return min(self.base_scan_interval, self.offline_scan_interval)
        return self.base_scan_interval

    def _effective_status(
        self,
        *,
        monitoring_enabled: bool,
        maintenance: bool,
        underlying_status: str,
        dependency_status: str | None,
    ) -> str:
        """Return the user-facing status after runtime policy is applied."""
        if not monitoring_enabled:
            return "disabled"
        if maintenance:
            return "maintenance"
        if dependency_status in _BLOCKING_DEPENDENCY_STATUSES:
            return "dependency_offline"
        return underlying_status

    def _metadata(
        self,
        snapshot: dict[str, Any],
        *,
        monitoring_enabled: bool,
        maintenance: bool,
        dependency_status: str | None,
    ) -> dict[str, Any]:
        """Attach configuration and runtime metadata to a metrics snapshot."""
        underlying_status = str(snapshot["status"])
        effective_status = self._effective_status(
            monitoring_enabled=monitoring_enabled,
            maintenance=maintenance,
            underlying_status=underlying_status,
            dependency_status=dependency_status,
        )
        maintenance_until = self.manager.maintenance_until(self.target_id)
        current_interval = self._adaptive_interval(underlying_status)
        self.update_interval = timedelta(seconds=current_interval)

        snapshot.update(
            {
                "target_id": self.target_id,
                "name": self.entry.title,
                "host": self.host,
                "port": self.port,
                "target": format_target(self.host, self.port),
                "group": self.group,
                "icon": self.icon,
                "monitoring_enabled": monitoring_enabled,
                "maintenance": maintenance,
                "maintenance_until": maintenance_until,
                "dependency_target_id": self.dependency_target_id or None,
                "dependency_name": self.manager.dependency_name(
                    self.dependency_target_id
                ),
                "dependency_status": dependency_status,
                "underlying_status": underlying_status,
                "status": effective_status,
                "scan_interval": self.base_scan_interval,
                "current_scan_interval": current_interval,
                "adaptive_polling": self.adaptive_polling,
                "degraded_scan_interval": self.degraded_scan_interval,
                "offline_scan_interval": self.offline_scan_interval,
                "timeout": self.timeout,
                "retries": self.retries,
                "retry_delay": self.retry_delay,
                "failure_threshold": self.metrics.failure_threshold,
                "recovery_threshold": self.metrics.recovery_threshold,
                "warning_latency_ms": self.metrics.warning_latency_ms,
                "critical_latency_ms": self.metrics.critical_latency_ms,
                "initial_stagger_seconds": self.initial_stagger_seconds,
            }
        )
        return snapshot

    async def _async_update_data(self) -> dict[str, Any]:
        monitoring_enabled = self.manager.monitoring_enabled(self.target_id)
        maintenance = self.manager.in_maintenance(
            self.target_id
        ) or scheduled_maintenance(
            str(self.probe_options.get("maintenance_schedule", "")), datetime.now(UTC)
        )

        probe_cycle_ms = None
        probe_queue_wait_ms = None
        if monitoring_enabled:
            if not self._initial_stagger_done and self.initial_stagger_seconds:
                await asyncio.sleep(self.initial_stagger_seconds)
            self._initial_stagger_done = True

            loop = asyncio.get_running_loop()
            cycle_started = loop.time()
            queue_started = loop.time()
            async with self.manager.probe_semaphore:
                probe_queue_wait_ms = round(
                    (loop.time() - queue_started) * 1000.0,
                    3,
                )
                if self.probe_type == "heartbeat":
                    now = datetime.now(UTC)
                    heartbeat = self.manager.heartbeat_at(self.target_id)
                    age = (
                        max(0, (now - heartbeat).total_seconds()) if heartbeat else None
                    )
                    healthy = age is not None and age <= int(
                        self.probe_options.get("heartbeat_max_age", 300)
                    )
                    sample = ProbeSample(
                        now,
                        healthy,
                        None,
                        1,
                        None if healthy else "heartbeat_missing_or_stale",
                        {"heartbeat_age_seconds": age},
                    )
                elif self.probe_type == "tcp":
                    sample = await async_tcp_probe(
                        self.host,
                        self.port,
                        timeout=self.timeout,
                        retries=self.retries,
                        retry_delay=self.retry_delay,
                    )
                else:
                    sample = await async_protocol_probe(
                        self.host,
                        self.port,
                        timeout=self.timeout,
                        retries=self.retries,
                        retry_delay=self.retry_delay,
                        options=self.probe_options,
                    )
            probe_cycle_ms = round((loop.time() - cycle_started) * 1000.0, 3)
            snapshot = self.metrics.record(sample)
            self.manager.persist_metrics(self.target_id, snapshot)
        else:
            sample = None
            snapshot = self.metrics.snapshot()

        dependency_status = self.manager.dependency_status(
            self.dependency_target_id or None
        )
        issue_id = f"missing_dependency_{self.target_id}"
        if (
            self.dependency_target_id
            and not self.manager.dependency_exists(self.dependency_target_id)
            and self.hass.state is CoreState.running
        ):
            ir.async_create_issue(
                self.hass,
                "ha_probulator",
                issue_id,
                is_fixable=False,
                is_persistent=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="missing_dependency",
                translation_placeholders={"target": self.entry.title},
            )
        else:
            ir.async_delete_issue(self.hass, "ha_probulator", issue_id)

        snapshot = self._metadata(
            snapshot,
            monitoring_enabled=monitoring_enabled,
            maintenance=maintenance,
            dependency_status=dependency_status,
        )
        snapshot["probe_cycle_ms"] = probe_cycle_ms
        snapshot["probe_queue_wait_ms"] = probe_queue_wait_ms
        snapshot["probe_type"] = self.probe_type
        snapshot["logical_device"] = self.probe_options.get("logical_device", "")
        snapshot["critical_service"] = self.probe_options.get("critical_service", True)
        snapshot["availability_goal"] = self.probe_options.get(
            "availability_goal", 99.9
        )
        snapshot["probe_details"] = sample.details or {} if sample is not None else {}
        now = datetime.now(UTC)
        history_state = (
            "planned"
            if maintenance and monitoring_enabled
            else "unknown"
            if not monitoring_enabled or snapshot["reachable"] is None
            else "available"
            if snapshot["reachable"]
            else "offline"
        )
        self.history.observe(
            now,
            history_state,
            maximum_gap=float(snapshot["current_scan_interval"]) + 65.0,
        )
        self.manager.persist_history(self.target_id, self.history.dump())
        monotonic = asyncio.get_running_loop().time()
        if not self._history_report or monotonic - self._history_report_at >= 60:
            self._history_report = self.history.report(now)
            self._history_report_at = monotonic
        snapshot["availability_windows"] = self._history_report
        snapshot["recent_incidents"] = self.history.incident_report(limit=10)

        current_status = str(snapshot["status"])
        previous_status = self._last_effective_status
        status_changed = self._has_update and current_status != previous_status

        if status_changed and current_status != "maintenance":
            checked_at = (
                sample.timestamp.isoformat()
                if sample is not None
                else snapshot.get("last_check")
            )
            if hasattr(checked_at, "isoformat"):
                checked_at = checked_at.isoformat()
            self.hass.bus.async_fire(
                EVENT_STATUS_CHANGED,
                {
                    "target_id": self.target_id,
                    "entry_id": self.entry.entry_id,
                    "name": self.entry.title,
                    "host": self.host,
                    "port": self.port,
                    "target": snapshot["target"],
                    "group": self.group,
                    "previous_status": previous_status,
                    "status": current_status,
                    "underlying_status": snapshot["underlying_status"],
                    "dependency_target_id": snapshot["dependency_target_id"],
                    "dependency_status": snapshot["dependency_status"],
                    "maintenance": maintenance,
                    "quality": snapshot["quality"],
                    "flapping": snapshot["flapping"],
                    "flap_transitions": snapshot["flap_transitions"],
                    "response_time_ms": snapshot["response_time_ms"],
                    "p95_response_time_ms": snapshot["p95_response_time_ms"],
                    "jitter_ms": snapshot["jitter_ms"],
                    "probe_cycle_ms": snapshot["probe_cycle_ms"],
                    "probe_queue_wait_ms": snapshot["probe_queue_wait_ms"],
                    "success_rate": snapshot["success_rate"],
                    "consecutive_failures": snapshot["consecutive_failures"],
                    "last_error": snapshot["last_error"],
                    "checked_at": checked_at,
                },
            )

        action = str(self.probe_options.get("notify_action", ""))
        if action and action.startswith("notify."):
            event = notification_transition(
                previous_status,
                current_status,
                self.manager.notified(self.target_id),
                bool(self.probe_options.get("notify_recovery", True)),
            )
            if event == "clear":
                self.manager.set_notified(self.target_id, False)
            elif event:
                try:
                    async with asyncio.timeout(10):
                        await self.hass.services.async_call(
                            "notify",
                            action.split(".", 1)[1],
                            {
                                "title": "HA Probulator",
                                "message": f"{self.entry.title}: {event}",
                            },
                            blocking=True,
                        )
                except Exception:
                    _LOGGER.warning("HA Probulator notification delivery failed")
                else:
                    self.manager.set_notified(self.target_id, event == "offline")
        self._last_effective_status = current_status
        self._has_update = True

        if status_changed:
            self.manager.notify_dependents(self.target_id)

        self.manager.refresh_group_entities()
        return snapshot
