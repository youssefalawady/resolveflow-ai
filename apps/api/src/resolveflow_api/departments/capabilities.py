"""Least-privilege capability registry for departmental tools."""

from __future__ import annotations

from enum import StrEnum


class DepartmentRole(StrEnum):
    ORDER = "order"
    WAREHOUSE = "warehouse"
    FINANCE = "finance"
    DELIVERY = "delivery"


class Capability(StrEnum):
    ORDER_READ = "orders.read"
    PAYMENT_READ = "finance.payment.read"
    REFUND_CREATE = "finance.refund.create"
    INVENTORY_READ = "warehouse.inventory.read"
    STOCK_RESERVE = "warehouse.stock.reserve"
    STOCK_RELEASE = "warehouse.stock.release"
    DELIVERY_READ = "delivery.read"
    SHIPMENT_CREATE = "delivery.shipment.create"


ROLE_CAPABILITIES: dict[DepartmentRole, frozenset[Capability]] = {
    DepartmentRole.ORDER: frozenset({Capability.ORDER_READ}),
    DepartmentRole.WAREHOUSE: frozenset(
        {
            Capability.INVENTORY_READ,
            Capability.STOCK_RESERVE,
            Capability.STOCK_RELEASE,
        }
    ),
    DepartmentRole.FINANCE: frozenset({Capability.PAYMENT_READ, Capability.REFUND_CREATE}),
    DepartmentRole.DELIVERY: frozenset({Capability.DELIVERY_READ, Capability.SHIPMENT_CREATE}),
}


class CapabilityDeniedError(PermissionError):
    """Raised when a department tries to use another department's tool."""


def capabilities_for(role: DepartmentRole) -> frozenset[Capability]:
    return ROLE_CAPABILITIES[role]


def require_capability(role: DepartmentRole, capability: Capability) -> None:
    if capability not in capabilities_for(role):
        raise CapabilityDeniedError(
            f"Role {role.value!r} does not have capability {capability.value!r}."
        )
