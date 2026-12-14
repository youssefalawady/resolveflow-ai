"""Read-only order department."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.departments.capabilities import (
    Capability,
    DepartmentRole,
    require_capability,
)
from resolveflow_api.models import Customer, Order, OrderLine


@dataclass(frozen=True)
class OrderLineView:
    id: uuid.UUID
    line_no: int
    sku: str
    description: str
    quantity: int
    delivered_quantity: int
    unit_price_minor: int


@dataclass(frozen=True)
class OrderView:
    id: uuid.UUID
    order_number: str
    customer_id: uuid.UUID
    customer_external_ref: str
    status: str
    currency: str
    delivery_fee_minor: int
    placed_at: datetime
    promised_delivery_at: datetime
    lines: tuple[OrderLineView, ...]


class OrderDepartment:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_order(
        self,
        role: DepartmentRole,
        *,
        order_number: str,
    ) -> OrderView | None:
        require_capability(role, Capability.ORDER_READ)
        row = (
            await self.session.execute(
                select(Order, Customer)
                .join(Customer, Customer.id == Order.customer_id)
                .where(Order.order_number == order_number)
            )
        ).one_or_none()
        if row is None:
            return None
        order, customer = row
        lines = (
            await self.session.execute(
                select(OrderLine).where(OrderLine.order_id == order.id).order_by(OrderLine.line_no)
            )
        ).scalars()
        return OrderView(
            id=order.id,
            order_number=order.order_number,
            customer_id=order.customer_id,
            customer_external_ref=customer.external_ref,
            status=order.status,
            currency=order.currency,
            delivery_fee_minor=order.delivery_fee_minor,
            placed_at=order.placed_at,
            promised_delivery_at=order.promised_delivery_at,
            lines=tuple(
                OrderLineView(
                    id=line.id,
                    line_no=line.line_no,
                    sku=line.sku,
                    description=line.description,
                    quantity=line.quantity,
                    delivered_quantity=line.delivered_quantity,
                    unit_price_minor=line.unit_price_minor,
                )
                for line in lines
            ),
        )
