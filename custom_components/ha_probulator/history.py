"""Bounded observation-based uptime and persistent incident history."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

WINDOWS = {"24h": 86400, "7d": 604800, "30d": 2592000, "90d": 7776000, "365d": 31536000}
VALID = {"available", "offline", "planned", "unknown"}
MAX_INTERVALS = 8192
MAX_INCIDENTS = 2048


def _iso(value: float | None) -> str | None:
    return datetime.fromtimestamp(value, UTC).isoformat() if value is not None else None


class AvailabilityHistory:
    """Maintain compact observed intervals without assuming uptime during gaps."""

    def __init__(
        self, data: dict[str, Any] | None = None, *, retention_days: int = 365
    ):
        data = data or {}
        self.retention = min(365, max(1, retention_days)) * 86400
        self.intervals = [list(item) for item in data.get("intervals", [])][
            -MAX_INTERVALS:
        ]
        self.incidents = [dict(item) for item in data.get("incidents", [])][
            -MAX_INCIDENTS:
        ]
        active = data.get("active")
        self.active = dict(active) if isinstance(active, dict) else None
        # Deliberately never restore the prior observation as a continuous session.
        self.last: tuple[float, str, float] | None = None
        if self.active:
            self.active["uncertain"] = True

    def _interval(self, start: float, end: float, state: str) -> None:
        if end <= start or state == "unknown":
            return
        if (
            self.intervals
            and self.intervals[-1][1] == start
            and self.intervals[-1][2] == state
        ):
            self.intervals[-1][1] = end
        else:
            self.intervals.append([start, end, state])

    def _prune(self, now: float) -> None:
        cutoff = now - self.retention
        self.intervals = [
            item for item in self.intervals[-MAX_INTERVALS:] if item[1] > cutoff
        ]
        if self.intervals and self.intervals[0][0] < cutoff:
            self.intervals[0][0] = cutoff
        self.incidents = [
            item for item in self.incidents[-MAX_INCIDENTS:] if item["end"] > cutoff
        ]

    def observe(self, at: datetime, state: str, *, maximum_gap: float) -> None:
        """Observe a debounced status, never filling a stale or restarted interval."""
        now = at.timestamp()
        if state not in VALID:
            state = "unknown"
        if self.last:
            previous, old_state, budget = self.last
            delta = now - previous
            if 0 < delta <= budget:
                self._interval(previous, now, old_state)
                if old_state == "offline" and self.active:
                    self.active["observed_downtime"] += delta
            elif delta < 0:
                # Wall-clock reversal must not cause overlapping or negative history.
                self.intervals = [item for item in self.intervals if item[1] <= now]
                self.incidents = [item for item in self.incidents if item["end"] <= now]
                if self.active:
                    self.active = None
            elif self.active:
                self.active["uncertain"] = True
        if state == "offline":
            if self.active is None:
                self.active = {
                    "start": now,
                    "last_observed": now,
                    "observed_downtime": 0.0,
                    "uncertain": False,
                }
            else:
                self.active["last_observed"] = now
        elif self.active and state == "unknown":
            self.active["uncertain"] = True
        elif self.active:
            closed = {
                **self.active,
                "end": now,
                "resolution": "recovered" if state == "available" else "maintenance",
            }
            self.incidents.append(closed)
            self.active = None
        self.last = (now, state, max(1.0, maximum_gap))
        self._prune(now)

    def _window(self, now: float, span: int) -> dict[str, Any]:
        cutoff = now - span
        values = {"available": 0.0, "offline": 0.0, "planned": 0.0}
        for start, end, state in self.intervals:
            values[state] += max(0.0, min(now, end) - max(cutoff, start))
        known = values["available"] + values["offline"]
        observed = known + values["planned"]
        return {
            "availability": round(values["available"] / known * 100, 4)
            if known
            else None,
            "coverage": round(min(100, observed / span * 100), 4),
            "available_seconds": round(values["available"], 3),
            "offline_seconds": round(values["offline"], 3),
            "planned_seconds": round(values["planned"], 3),
            "unknown_seconds": round(max(0, span - observed), 3),
        }

    def report(self, at: datetime) -> dict[str, Any]:
        now = at.timestamp()
        return {key: self._window(now, span) for key, span in WINDOWS.items()}

    @staticmethod
    def _public_incident(item: dict[str, Any]) -> dict[str, Any]:
        return {
            **item,
            "start": _iso(item["start"]),
            "last_observed": _iso(item["last_observed"]),
            "end": _iso(item.get("end")),
            "observed_downtime": round(item["observed_downtime"], 3),
        }

    def incident_report(self, limit: int = 20) -> list[dict[str, Any]]:
        items = self.incidents + ([self.active] if self.active else [])
        return [self._public_incident(item) for item in reversed(items[-limit:])]

    def dump(self) -> dict[str, Any]:
        return {
            "intervals": self.intervals,
            "incidents": self.incidents,
            "active": self.active,
        }
