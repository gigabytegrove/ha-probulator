"""Status policy applied on top of a target's own probe results."""

from __future__ import annotations

# A disabled upstream target is not being checked, so it says nothing about the
# network path and never changes the status of its dependents.
UNAVAILABLE_DEPENDENCY_STATUSES = frozenset({"offline", "dependency_offline"})


def effective_status(
    *,
    monitoring_enabled: bool,
    maintenance: bool,
    underlying_status: str,
    dependency_status: str | None,
    answering: bool,
) -> str:
    """Return the user-facing status of a target.

    A dependency only explains why a target is not answering. A target that
    answers its own probe keeps its own status, whatever its upstream reports.
    """
    if not monitoring_enabled:
        return "disabled"
    if maintenance:
        return "maintenance"
    if not answering:
        if dependency_status == "maintenance":
            return "maintenance"
        if dependency_status in UNAVAILABLE_DEPENDENCY_STATUSES:
            return "dependency_offline"
    return underlying_status
