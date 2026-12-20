"""Demo shop: each tester makes their own customer and orders to complain about.

Development and test only (404 elsewhere, through ``complaint_session``). Orders are fictional:
paid with a masked demo card, delivered by a simulated carrier, in one of a few scenarios that
the policy and the agents can tell apart.
"""

import secrets
from datetime import datetime, timedelta
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.models import Customer, Delivery, InventoryItem, Order, OrderLine, Payment
from resolveflow_api.routes.complaints import Clock, CustomerRef, complaint_session

router = APIRouter(prefix="/demo", tags=["demo"])

Session = Annotated[AsyncSession, Depends(complaint_session)]
Scenario = Literal["delivered", "damaged", "missing_item", "late"]
DELIVERY_FEE_MINOR = 5000

SCENARIOS: dict[str, str] = {
    "delivered": "Delivered on time, nothing reported",
    "damaged": "Delivered; the carrier reported damage",
    "missing_item": "Delivered one short; the warehouse reported a packing exception",
    "late": "Still in transit, days past the promised date",
}


class Product(BaseModel):
    sku: str
    description: str
    unit_price_minor: int
    available: int


class NewCustomer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    language: Literal["ar", "en"] = "ar"


class CustomerOut(BaseModel):
    customer_ref: str
    name: str


class CartItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    quantity: Annotated[int, Field(strict=True, ge=1, le=5)] = 1


class NewOrder(BaseModel):
    """A cart: one order line per product."""

    model_config = ConfigDict(extra="forbid")

    items: Annotated[list[CartItem], Field(min_length=1, max_length=20)]
    scenario: Scenario = "delivered"

    @field_validator("items")
    @classmethod
    def one_line_per_product(cls, items: list[CartItem]) -> list[CartItem]:
        if len({item.sku for item in items}) != len(items):
            raise ValueError("List each product once, with its quantity.")
        return items


class OrderLineOut(BaseModel):
    description: str
    quantity: int
    delivered_quantity: int
    unit_price_minor: int


class OrderOut(BaseModel):
    order_number: str
    status: str
    placed_at: datetime
    total_minor: int
    currency: str
    delivery: str
    lines: list[OrderLineOut]


@router.get("/catalog")
async def catalog(session: Session) -> list[Product]:
    items = (await session.scalars(select(InventoryItem).order_by(InventoryItem.sku))).all()
    return [
        Product(
            sku=item.sku,
            description=item.description,
            unit_price_minor=item.unit_price_minor,
            available=item.on_hand - item.reserved,
        )
        for item in items
    ]


@router.get("/scenarios")
async def scenarios() -> dict[str, str]:
    return SCENARIOS


@router.post("/customers", status_code=201)
async def new_customer(body: NewCustomer, session: Session, now: Clock) -> CustomerOut:
    ref = f"WEB-{secrets.token_hex(5).upper()}"
    async with session.begin():
        session.add(
            Customer(
                id=uuid4(),
                external_ref=ref,
                name=body.name,
                language=body.language,
                phone_masked="+20 *** *** 0000",
                created_at=now,
            )
        )
    return CustomerOut(customer_ref=ref, name=body.name)


async def owner(session: AsyncSession, customer_ref: str) -> Customer:
    customer = await session.scalar(select(Customer).where(Customer.external_ref == customer_ref))
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found.")
    return customer


@router.get("/orders")
async def my_orders(customer_ref: CustomerRef, session: Session) -> list[OrderOut]:
    async with session.begin():
        customer = await owner(session, customer_ref)
        orders = (
            await session.scalars(
                select(Order)
                .where(Order.customer_id == customer.id)
                .order_by(Order.placed_at.desc())
            )
        ).all()
        out = []
        for order in orders:
            lines = (
                await session.scalars(
                    select(OrderLine)
                    .where(OrderLine.order_id == order.id)
                    .order_by(OrderLine.line_no)
                )
            ).all()
            delivery = await session.scalar(select(Delivery).where(Delivery.order_id == order.id))
            out.append(
                OrderOut(
                    order_number=order.order_number,
                    status=order.status,
                    placed_at=order.placed_at,
                    total_minor=sum(line.quantity * line.unit_price_minor for line in lines)
                    + order.delivery_fee_minor,
                    currency=order.currency,
                    delivery=delivery.status if delivery else "UNKNOWN",
                    lines=[
                        OrderLineOut(
                            description=line.description,
                            quantity=line.quantity,
                            delivered_quantity=line.delivered_quantity,
                            unit_price_minor=line.unit_price_minor,
                        )
                        for line in lines
                    ],
                )
            )
    return out


@router.post("/orders", status_code=201)
async def new_order(
    body: NewOrder, customer_ref: CustomerRef, session: Session, now: Clock
) -> OrderOut:
    if body.scenario == "missing_item" and sum(item.quantity for item in body.items) < 2:
        raise HTTPException(status_code=422, detail="A missing item needs a quantity of 2 or more.")
    async with session.begin():
        customer = await owner(session, customer_ref)
        products = {
            product.sku: product
            for product in await session.scalars(
                select(InventoryItem).where(InventoryItem.sku.in_([i.sku for i in body.items]))
            )
        }
        if len(products) != len(body.items):
            raise HTTPException(status_code=422, detail="Unknown product.")
        number = f"ORD-{secrets.randbelow(90000) + 10000}"
        while await session.scalar(select(Order.id).where(Order.order_number == number)):
            number = f"ORD-{secrets.randbelow(90000) + 10000}"
        late = body.scenario == "late"
        placed = now - timedelta(days=10 if late else 6)
        promised = now - timedelta(days=4 if late else 3)
        order = Order(
            id=uuid4(),
            order_number=number,
            customer_id=customer.id,
            status="SHIPPED" if late else "DELIVERED",
            currency="EGP",
            delivery_fee_minor=DELIVERY_FEE_MINOR,
            placed_at=placed,
            promised_delivery_at=promised,
            created_at=now,
        )
        # The missing piece comes off the product with the most pieces.
        most = max(range(len(body.items)), key=lambda index: body.items[index].quantity)
        lines = []
        for index, item in enumerate(body.items):
            short = body.scenario == "missing_item" and index == most
            lines.append(
                OrderLine(
                    id=uuid4(),
                    order_id=order.id,
                    line_no=index + 1,
                    sku=item.sku,
                    description=products[item.sku].description,
                    quantity=item.quantity,
                    unit_price_minor=products[item.sku].unit_price_minor,
                    delivered_quantity=0 if late else item.quantity - int(short),
                )
            )
        total = sum(line.quantity * line.unit_price_minor for line in lines) + DELIVERY_FEE_MINOR
        payment = Payment(
            id=uuid4(),
            order_id=order.id,
            amount_minor=total,
            refunded_minor=0,
            currency="EGP",
            status="CAPTURED",
            method_masked="Visa **** 4242",
            captured_at=placed,
        )
        delivery = Delivery(
            id=uuid4(),
            order_id=order.id,
            status="IN_TRANSIT" if late else "DELIVERED",
            carrier="SimCarrier",
            delivered_at=None if late else promised,
            last_tracking_at=now - timedelta(hours=3) if late else None,
            estimated_delivery_at=now + timedelta(days=1) if late else None,
            carrier_damage_event=body.scenario == "damaged",
            warehouse_packing_exception=body.scenario == "missing_item",
            address_confirmed=True,
        )
        session.add(order)
        await session.flush()
        session.add_all([*lines, payment, delivery])
    return OrderOut(
        order_number=number,
        status=order.status,
        placed_at=placed,
        total_minor=total,
        currency="EGP",
        delivery=delivery.status,
        lines=[
            OrderLineOut(
                description=line.description,
                quantity=line.quantity,
                delivered_quantity=line.delivered_quantity,
                unit_price_minor=line.unit_price_minor,
            )
            for line in lines
        ],
    )
