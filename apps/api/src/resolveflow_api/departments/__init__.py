"""Least-privilege simulated departmental services."""

from resolveflow_api.departments.capabilities import (
    Capability,
    CapabilityDeniedError,
    DepartmentRole,
    capabilities_for,
)

__all__ = [
    "Capability",
    "CapabilityDeniedError",
    "DepartmentRole",
    "capabilities_for",
]
