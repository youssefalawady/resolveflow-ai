"""Delivery reads and idempotent replacement-shipment creation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.actions import (
    ActionExecutor,
    ActionOutcome,
    MutationAuthorization,
    OperationRejectedError,
)
from resolveflow_api.departments.capabilities import (
    Capability,
    DepartmentRole,
    require_capability,
)
from resolveflow_api.departments.common import require_case, require_case_order
from resolveflow_api.failures import NO_FAILURES, FailureInjector
from resolveflow_api.models import (
    Delivery,
    InventoryItem,
    Order,
    OrderLine,
    Shipment,
    StockReservation,
)


@dataclass(frozen=True)
class DeliveryView:
    order_id: uuid.UUID
    status: str
    carrier: str
    delivered_at: datetime | None
    last_tracking_at: datetime | None
    estimated_delivery_at: datetime | None
    carrier_damage_event: bool
    warehouse_packing_exception: bool
    address_confirmed: bool
    note: str | None


class DeliveryDepartment:
    def __init__(
        self,
        session: AsyncSession,
        *,
        failures: FailureInjector = NO_FAILURES,
    ) -> None:
        self.session = session
        self.executor = ActionExecutor(session, failures=failures)

    async def get_delivery(
        self,
        role: DepartmentRole,
        *,
        order_id: uuid.UUID,
    ) -> DeliveryView | None:
        require_capability(role, Capability.DELIVERY_READ)
        delivery = (
            await self.session.execute(select(Delivery).where(Delivery.order_id == order_id))
        ).scalar_one_or_none()
        if delivery is None:
            return None
        return DeliveryView(
            order_id=delivery.order_id,
            status=delivery.status,
            carrier=delivery.carrier,
            delivered_at=delivery.delivered_at,
            last_tracking_at=delivery.last_tracking_at,
            estimated_delivery_at=delivery.estimated_delivery_at,
            carrier_damage_event=delivery.carrier_damage_event,
            warehouse_packing_exception=delivery.warehouse_packing_exception,
            address_confirmed=delivery.address_confirmed,
            note=delivery.note,
        )

    async def create_replacement_shipment(
        self,
        role: DepartmentRole,
        *,
        case_id: uuid.UUID,
        order_id: uuid.UUID,
        reservation_id: uuid.UUID,
        idempotency_key: str,
        authorization: MutationAuthorization,
    ) -> ActionOutcome:
        require_capability(role, Capability.SHIPMENT_CREATE)
        await require_case(self.session, case_id)
        params = {
            "order_id": str(order_id),
            "reservation_id": str(reservation_id),
            "kind": "REPLACEMENT",
        }

        async def effect() -> dict[str, object]:
            order = await self.session.get(Order, order_id)
            if order is None:
                raise OperationRejectedError("ORDER_NOT_FOUND", "The order does not exist.")
            await require_case_order(self.session, case_id=case_id, order_id=order_id)
            reservation = (
                await self.session.execute(
                    select(StockReservation)
                    .where(StockReservation.id == reservation_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalar_one_or_none()
            if reservation is None:
                raise OperationRejectedError(
                    "RESERVATION_NOT_FOUND", "The stock reservation does not exist."
                )
            if reservation.case_id != case_id:
                raise OperationRejectedError(
                    "RESERVATION_CASE_MISMATCH",
                    "The reservation is not owned by this case.",
                )
            if reservation.status != "ACTIVE":
                raise OperationRejectedError(
                    "RESERVATION_NOT_ACTIVE",
                    "Only an active reservation can become a shipment.",
                )
            ordered = await self.session.scalar(
                select(func.coalesce(func.sum(OrderLine.quantity), 0)).where(
                    OrderLine.order_id == order_id, OrderLine.sku == reservation.sku
                )
            )
            if reservation.quantity > (ordered or 0):
                raise OperationRejectedError(
                    "REPLACEMENT_NOT_IN_ORDER",
                    "The replacement does not match what the order contains.",
                )
            item = (
                await self.session.execute(
                    select(InventoryItem)
                    .where(InventoryItem.sku == reservation.sku)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalar_one()
            if item.reserved < reservation.quantity or item.on_hand < reservation.quantity:
                raise OperationRejectedError(
                    "INVENTORY_RESERVATION_MISMATCH",
                    "The inventory no longer covers the reservation.",
                )
            shipment = Shipment(
                order_id=order_id,
                reservation_id=reservation.id,
                kind="REPLACEMENT",
                sku=reservation.sku,
                quantity=reservation.quantity,
                status="CREATED",
                idempotency_key=idempotency_key.strip(),
            )
            self.session.add(shipment)
            reservation.status = "CONSUMED"
            item.reserved -= reservation.quantity
            item.on_hand -= reservation.quantity
            await self.session.flush()
            return self._shipment_result(shipment)

        async def reconcile() -> dict[str, object] | None:
            shipment = (
                await self.session.execute(
                    select(Shipment).where(Shipment.idempotency_key == idempotency_key.strip())
                )
            ).scalar_one_or_none()
            return self._shipment_result(shipment) if shipment else None

        return await self.executor.execute(
            case_id=case_id,
            action_type="create_shipment",
            idempotency_key=idempotency_key,
            params=params,
            authorization=authorization,
            effect=effect,
            reconcile=reconcile,
        )

    @staticmethod
    def _shipment_result(shipment: Shipment) -> dict[str, object]:
        return {
            "shipment_id": str(shipment.id),
            "order_id": str(shipment.order_id),
            "reservation_id": str(shipment.reservation_id),
            "kind": shipment.kind,
            "sku": shipment.sku,
            "quantity": shipment.quantity,
            "status": shipment.status,
        }
