"""Pure operational policies for HA Probulator."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, time
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_OPERATION_OPTIONS = {
    "logical_device": "",
    "critical_service": True,
    "availability_goal": 99.9,
    "maintenance_schedule": "",
    "notify_action": "",
    "notify_recovery": True,
    "heartbeat_max_age": 300,
}


def normalize_operations(raw: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate configuration from UI and portable bundles."""
    values = dict(DEFAULT_OPERATION_OPTIONS)
    errors = {}
    for key, limit in (
        ("logical_device", 80),
        ("maintenance_schedule", 1000),
        ("notify_action", 120),
    ):
        value = raw.get(key, values[key])
        if (
            not isinstance(value, str)
            or len(value) > limit
            or any(ord(c) < 32 for c in value)
        ):
            errors[key] = "invalid_operation_option"
        else:
            values[key] = value.strip()
    for key in ("critical_service", "notify_recovery"):
        value = raw.get(key, values[key])
        if not isinstance(value, bool):
            errors[key] = "invalid_operation_option"
        else:
            values[key] = value
    try:
        goal = float(raw.get("availability_goal", 99.9))
        if not 0 < goal <= 100:
            raise ValueError
        values["availability_goal"] = goal
    except (ValueError, TypeError, OverflowError):
        errors["availability_goal"] = "invalid_operation_option"
    try:
        age = raw.get("heartbeat_max_age", 300)
        if (
            isinstance(age, bool)
            or int(age) != float(age)
            or not 10 <= int(age) <= 86400
        ):
            raise ValueError
        values["heartbeat_max_age"] = int(age)
    except (ValueError, TypeError, OverflowError):
        errors["heartbeat_max_age"] = "invalid_operation_option"
    action = values["notify_action"]
    if action and (
        not action.startswith("notify.")
        or not action[7:]
        or not all(c.isascii() and (c.isalnum() or c == "_") for c in action[7:])
    ):
        errors["notify_action"] = "invalid_operation_option"
    try:
        parse_schedule(values["maintenance_schedule"])
    except (ValueError, TypeError, KeyError, ZoneInfoNotFoundError):
        errors["maintenance_schedule"] = "invalid_operation_option"
    return values, errors


def parse_schedule(raw: str) -> tuple[ZoneInfo, set[int], time, time] | None:
    """Parse one weekly local-time window; weekdays follow ISO Monday=1."""
    if not raw:
        return None
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {"timezone", "days", "start", "end"}:
        raise ValueError("invalid schedule")
    days = data["days"]
    if (
        not isinstance(days, list)
        or not days
        or any(type(day) is not int or not 1 <= day <= 7 for day in days)
    ):
        raise ValueError("invalid days")
    start, end = (time.fromisoformat(data[key]) for key in ("start", "end"))
    if start.tzinfo or end.tzinfo or start == end:
        raise ValueError("invalid time")
    return ZoneInfo(data["timezone"]), set(days), start, end


def scheduled_maintenance(raw: str, now: datetime) -> bool:
    """Evaluate overnight weekly maintenance in its named timezone."""
    parsed = parse_schedule(raw)
    if parsed is None:
        return False
    zone, days, start, end = parsed
    local = now.astimezone(zone)
    day = local.isoweekday()
    current = local.time()
    if start < end:
        return day in days and start <= current < end
    return (day in days and current >= start) or (
        (day - 2) % 7 + 1 in days and current < end
    )


def aggregate_services(members: list[dict[str, Any]]) -> str:
    """Critical failure is offline; optional failure is degraded."""
    active = [m for m in members if m.get("status") not in {"maintenance", "disabled"}]
    if not active:
        return "unknown"
    if any(
        m.get("critical_service", True)
        and m.get("status") in {"offline", "dependency_offline"}
        for m in active
    ):
        return "offline"
    if any(
        m.get("status")
        not in {"online", "degraded", "unstable", "offline", "dependency_offline"}
        for m in active
    ):
        return "unknown"
    return "online" if all(m.get("status") == "online" for m in active) else "degraded"


def notification_transition(
    previous: str, current: str, notified: bool, recover: bool
) -> str | None:
    """Only alert direct outages and recoveries; avoid dependent cascades."""
    if current == "offline" and not notified:
        return "offline"
    if current in {"online", "degraded", "unstable"} and notified:
        return "recovered" if recover else "clear"
    return None


def report_csv(rows: list[dict[str, Any]]) -> str:
    """Export availability windows; neutralize spreadsheet formula prefixes."""

    def cell(value: Any) -> Any:
        if isinstance(value, str) and value.startswith(
            ("=", "+", "-", "@", "\t", "\r")
        ):
            return "'" + value
        return value

    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    fields = [
        "target",
        "period",
        "availability",
        "coverage",
        "available_seconds",
        "offline_seconds",
        "planned_seconds",
        "unknown_seconds",
    ]
    writer.writerow(fields)
    for row in rows:
        for period, values in row.get("availability_windows", {}).items():
            writer.writerow(
                [
                    cell(row.get("name", "")),
                    period,
                    *(values.get(key) for key in fields[2:]),
                ]
            )
    return stream.getvalue()
