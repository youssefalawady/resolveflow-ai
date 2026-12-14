"""Warehouse inventory reads plus idempotent reserve/release operations."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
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
from resolveflow_api.departments.common import require_case, require_positive
from resolveflow_api.failures import NO_FAILURES, FailureInjector
from resolveflow_api.models import InventoryItem, StockReservation


@dataclass(frozen=True)
class InventoryView:
    sku: str
    description: str
    on_hand: int
    reserved: int
    available: int
    unit_price_minor: int


class WarehouseDepartment:
    def __init__(
        self,
        session: AsyncSession,
        *,
        failures: FailureInjector = NO_FAILURES,
    ) -> None:
        self.session = session
        self.executor = ActionExecutor(session, failures=failures)

    async def get_inventory(
        self,
        role: DepartmentRole,
        *,
        sku: str,
    ) -> InventoryView | None:
        require_capability(role, Capability.INVENTORY_READ)
        item = await self.session.get(InventoryItem, sku)
        if item is None:
            return None
        return self._inventory_view(item)

    async def reserve(
        self,
        role: DepartmentRole,
        *,
        case_id: uuid.UUID,
        sku: str,
        quantity: int,
        idempotency_key: str,
        authorization: MutationAuthorization,
    ) -> ActionOutcome:
        require_capability(role, Capability.STOCK_RESERVE)
        require_positive(quantity, "quantity")
        await require_case(self.session, case_id)
        params = {"sku": sku, "quantity": quantity}

        async def effect() -> dict[str, object]:
            item = (
                await self.session.execute(
                    select(InventoryItem)
                    .where(InventoryItem.sku == sku)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalar_one_or_none()
            if item is None:
                raise OperationRejectedError("SKU_NOT_FOUND", "The inventory item does not exist.")
            available = item.on_hand - item.reserved
            if quantity > available:
                raise OperationRejectedError(
                    "INSUFFICIENT_STOCK",
                    f"Only {available} unit(s) are available for reservation.",
                )
            reservation = StockReservation(
                sku=sku,
                quantity=quantity,
                status="ACTIVE",
                case_id=case_id,
                idempotency_key=idempotency_key.strip(),
            )
            self.session.add(reservation)
            item.reserved += quantity
            await self.session.flush()
            return {
                "reservation_id": str(reservation.id),
                "sku": sku,
                "quantity": quantity,
                "status": reservation.status,
            }

        async def reconcile() -> dict[str, object] | None:
            reservation = (
                await self.session.execute(
                    select(StockReservation).where(
                        StockReservation.idempotency_key == idempotency_key.strip()
                    )
                )
            ).scalar_one_or_none()
            return self._reservation_result(reservation) if reservation else None

        return await self.executor.execute(
            case_id=case_id,
            action_type="reserve_stock",
            idempotency_key=idempotency_key,
            params=params,
            authorization=authorization,
            effect=effect,
            reconcile=reconcile,
        )

    async def release(
        self,
        role: DepartmentRole,
        *,
        case_id: uuid.UUID,
        reservation_id: uuid.UUID,
        idempotency_key: str,
        authorization: MutationAuthorization,
        compensates_action_id: uuid.UUID | None = None,
    ) -> ActionOutcome:
        require_capability(role, Capability.STOCK_RELEASE)
        await require_case(self.session, case_id)
        params = {"reservation_id": str(reservation_id)}

        async def effect() -> dict[str, object]:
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
            if reservation.status == "CONSUMED":
                raise OperationRejectedError(
                    "RESERVATION_CONSUMED",
                    "A reservation used by a shipment cannot be released.",
                )
            if reservation.status == "RELEASED":
                return self._reservation_result(reservation)
            item = (
                await self.session.execute(
                    select(InventoryItem)
                    .where(InventoryItem.sku == reservation.sku)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalar_one()
            if item.reserved < reservation.quantity:
                raise OperationRejectedError(
                    "INVENTORY_RESERVATION_MISMATCH",
                    "The inventory total is smaller than the active reservation.",
                )
            item.reserved -= reservation.quantity
            reservation.status = "RELEASED"
            reservation.released_at = datetime.now(UTC)
            await self.session.flush()
            return self._reservation_result(reservation)

        async def reconcile() -> dict[str, object] | None:
            reservation = await self.session.get(StockReservation, reservation_id)
            if reservation is None or reservation.status != "RELEASED":
                return None
            return self._reservation_result(reservation)

        return await self.executor.execute(
            case_id=case_id,
            action_type="release_stock",
            idempotency_key=idempotency_key,
            params=params,
            authorization=authorization,
            effect=effect,
            reconcile=reconcile,
            compensates_action_id=compensates_action_id,
        )

    @staticmethod
    def _inventory_view(item: InventoryItem) -> InventoryView:
        return InventoryView(
            sku=item.sku,
            description=item.description,
            on_hand=item.on_hand,
            reserved=item.reserved,
            available=item.on_hand - item.reserved,
            unit_price_minor=item.unit_price_minor,
        )

    @staticmethod
    def _reservation_result(reservation: StockReservation) -> dict[str, object]:
        return {
            "reservation_id": str(reservation.id),
            "sku": reservation.sku,
            "quantity": reservation.quantity,
            "status": reservation.status,
        }
