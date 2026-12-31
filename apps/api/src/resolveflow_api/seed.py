"""Deterministic seed/reset for fictional scenarios (development and test only).

Everything here is fictional demo data. Identifiers are ``uuid5`` values derived from
stable names and every timestamp is relative to one clock. Library callers (tests) get the
fixed :data:`SCENARIO_NOW`, so the same call always produces the same database state. The
command line uses the current time instead, because the API judges complaint windows and
tracking freshness against the real clock. Tracking goes stale after a day, so load the
scenarios again on the day of a demo.

Command line (inside the api container or with ``PYTHONPATH=src``)::

    python -m resolveflow_api.seed reset            # empty all business tables
    python -m resolveflow_api.seed load             # reset, then load every scenario
    python -m resolveflow_api.seed load damaged_item late_delivery
    python -m resolveflow_api.seed list
"""

from __future__ import annotations

import argparse
import asyncio
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from resolveflow_api.models import (
    Case,
    CaseEvent,
    Customer,
    Delivery,
    InventoryItem,
    Order,
    OrderLine,
    Payment,
    StockReservation,
)

SEED_NAMESPACE = uuid.UUID("5a1f3c52-0d9e-4c1f-9a53-6b0c2d7e4f10")
SCENARIO_NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
ALLOWED_ENVIRONMENTS = frozenset({"development", "test"})
POLICY_VERSION = "resolveflow-demo-draft-v1"

# Every table owned by the application except ``service_metadata`` / ``alembic_version``.
BUSINESS_TABLES = (
    "conversations",
    "case_events",
    "action_attempts",
    "actions",
    "evidence",
    "case_issues",
    "shipments",
    "stock_reservations",
    "refunds",
    "payments",
    "deliveries",
    "cases",
    "order_lines",
    "orders",
    "inventory_items",
    "customers",
)


class SeedNotAllowedError(RuntimeError):
    """Raised when seed/reset is attempted outside development or test."""


def stable_id(*parts: str) -> uuid.UUID:
    return uuid.uuid5(SEED_NAMESPACE, "/".join(parts))


@dataclass(frozen=True)
class LineSpec:
    sku: str
    description: str
    quantity: int
    unit_price_minor: int
    delivered_quantity: int


@dataclass(frozen=True)
class ScenarioSpec:
    name: str
    summary: str
    language: str
    lines: tuple[LineSpec, ...]
    delivery_fee_minor: int
    # Times are expressed as offsets from SCENARIO_NOW (negative = in the past).
    placed_offset: timedelta
    promised_offset: timedelta
    delivery_status: str
    delivered_offset: timedelta | None
    stock: dict[str, tuple[int, int]]  # sku -> (on_hand, reserved)
    carrier_damage_event: bool = False
    warehouse_packing_exception: bool = False
    tracking_offset: timedelta | None = None
    estimated_offset: timedelta | None = None
    note: str | None = None


@dataclass(frozen=True)
class ScenarioIds:
    """Identifiers of the rows created for one scenario (for tests and the workflow)."""

    name: str
    customer_id: uuid.UUID
    order_id: uuid.UUID
    order_number: str
    case_id: uuid.UUID
    case_number: str
    payment_id: uuid.UUID
    line_ids: tuple[uuid.UUID, ...]
    skus: tuple[str, ...]
    meta: dict[str, str] = field(default_factory=dict)


SPEAKER = LineSpec("SKU-SPEAKER", "Bluetooth speaker", 1, 150_000, 1)
# Own SKU: stock is shared per SKU, so reusing SKU-KETTLE would mix in the stock of
# ``missing_item`` and the "out of stock" situation would disappear.
SCARCE_KETTLE = LineSpec("SKU-KETTLE-PRO", "Electric kettle (pro)", 1, 90_000, 1)

SCENARIOS: dict[str, ScenarioSpec] = {
    spec.name: spec
    for spec in (
        ScenarioSpec(
            name="damaged_item",
            summary="Delivered 3 days ago; damaged speaker; replacement stock available.",
            language="ar",
            lines=(SPEAKER,),
            delivery_fee_minor=5_000,
            placed_offset=timedelta(days=-8),
            promised_offset=timedelta(days=-3),
            delivery_status="DELIVERED",
            delivered_offset=timedelta(days=-3),
            stock={"SKU-SPEAKER": (5, 0)},
            carrier_damage_event=True,
        ),
        ScenarioSpec(
            name="missing_item",
            summary="Delivered 2 days ago; the kettle in a two-item order never arrived.",
            language="en",
            lines=(
                LineSpec("SKU-LAMP", "Desk lamp", 1, 60_000, 1),
                LineSpec("SKU-KETTLE", "Electric kettle", 1, 90_000, 0),
            ),
            delivery_fee_minor=5_000,
            placed_offset=timedelta(days=-6),
            promised_offset=timedelta(days=-2),
            delivery_status="DELIVERED",
            delivered_offset=timedelta(days=-2),
            stock={"SKU-LAMP": (4, 0), "SKU-KETTLE": (3, 0)},
            warehouse_packing_exception=True,
        ),
        ScenarioSpec(
            name="late_delivery",
            summary="In transit, 3 days past the promised date, credible new estimate.",
            language="ar",
            lines=(LineSpec("SKU-LAMP", "Desk lamp", 1, 60_000, 0),),
            delivery_fee_minor=5_000,
            placed_offset=timedelta(days=-9),
            promised_offset=timedelta(days=-3),
            delivery_status="IN_TRANSIT",
            delivered_offset=None,
            stock={"SKU-LAMP": (4, 0)},
            tracking_offset=timedelta(hours=-6),
            estimated_offset=timedelta(days=1),
        ),
        ScenarioSpec(
            name="out_of_window_refund",
            summary="Delivered 30 days ago; the customer asks for a refund outside every window.",
            language="en",
            lines=(SPEAKER,),
            delivery_fee_minor=5_000,
            placed_offset=timedelta(days=-36),
            promised_offset=timedelta(days=-31),
            delivery_status="DELIVERED",
            delivered_offset=timedelta(days=-30),
            stock={"SKU-SPEAKER": (5, 0)},
        ),
        ScenarioSpec(
            name="low_stock_replacement",
            summary="Damaged item delivered 2 days ago; the only unit in stock is reserved.",
            language="ar",
            lines=(SCARCE_KETTLE,),
            delivery_fee_minor=0,
            placed_offset=timedelta(days=-7),
            promised_offset=timedelta(days=-2),
            delivery_status="DELIVERED",
            delivered_offset=timedelta(days=-2),
            stock={"SKU-KETTLE-PRO": (1, 1)},
            carrier_damage_event=True,
        ),
    )
}


def _require_environment(app_env: str) -> None:
    if app_env not in ALLOWED_ENVIRONMENTS:
        raise SeedNotAllowedError(
            f"Seed/reset is only available in development or test, not {app_env!r}."
        )


async def reset_database(engine: AsyncEngine, app_env: str) -> None:
    """Remove all business data. Schema and ``alembic_version`` are left untouched."""
    _require_environment(app_env)
    tables = ", ".join(BUSINESS_TABLES)
    async with engine.begin() as connection:
        await connection.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"))


async def seed_scenario(
    session: AsyncSession, name: str, app_env: str, *, now: datetime = SCENARIO_NOW
) -> ScenarioIds:
    """Insert one scenario (customer, order, payment, delivery, stock, case)."""
    _require_environment(app_env)
    spec = SCENARIOS[name]

    customer_id = stable_id(name, "customer")
    order_id = stable_id(name, "order")
    payment_id = stable_id(name, "payment")
    case_id = stable_id(name, "case")
    order_number = f"ORD-{name.upper().replace('_', '-')}"
    case_number = f"CASE-{name.upper().replace('_', '-')}"

    session.add(
        Customer(
            id=customer_id,
            external_ref=f"CUST-{name.upper().replace('_', '-')}",
            name=f"Demo Customer ({name})",
            language=spec.language,
            phone_masked="+20 *** *** 0000",
        )
    )
    session.add(
        Order(
            id=order_id,
            order_number=order_number,
            customer_id=customer_id,
            status="DELIVERED" if spec.delivery_status == "DELIVERED" else "SHIPPED",
            currency="EGP",
            delivery_fee_minor=spec.delivery_fee_minor,
            placed_at=now + spec.placed_offset,
            promised_delivery_at=now + spec.promised_offset,
        )
    )
    await session.flush()  # parents must exist before children

    line_ids: list[uuid.UUID] = []
    total_minor = spec.delivery_fee_minor
    for index, line in enumerate(spec.lines, start=1):
        line_id = stable_id(name, "line", str(index))
        line_ids.append(line_id)
        total_minor += line.unit_price_minor * line.quantity
        session.add(
            OrderLine(
                id=line_id,
                order_id=order_id,
                line_no=index,
                sku=line.sku,
                description=line.description,
                quantity=line.quantity,
                unit_price_minor=line.unit_price_minor,
                delivered_quantity=line.delivered_quantity,
            )
        )

    session.add(
        Payment(
            id=payment_id,
            order_id=order_id,
            amount_minor=total_minor,
            refunded_minor=0,
            currency="EGP",
            status="CAPTURED",
            method_masked="Visa **** 4417",
            captured_at=now + spec.placed_offset,
        )
    )
    session.add(
        Delivery(
            id=stable_id(name, "delivery"),
            order_id=order_id,
            status=spec.delivery_status,
            delivered_at=(now + spec.delivered_offset) if spec.delivered_offset else None,
            last_tracking_at=(now + spec.tracking_offset) if spec.tracking_offset else None,
            estimated_delivery_at=(now + spec.estimated_offset) if spec.estimated_offset else None,
            carrier_damage_event=spec.carrier_damage_event,
            warehouse_packing_exception=spec.warehouse_packing_exception,
            address_confirmed=True,
            note=spec.note,
        )
    )

    for line in spec.lines:
        on_hand, reserved = spec.stock[line.sku]
        existing = await session.get(InventoryItem, line.sku)
        if existing is None:
            session.add(
                InventoryItem(
                    sku=line.sku,
                    description=line.description,
                    unit_price_minor=line.unit_price_minor,
                    on_hand=on_hand,
                    reserved=reserved,
                )
            )
            if reserved:
                await session.flush()  # the reservation references the inventory row
                # Held by another (unmodelled) order, so it belongs to no case. It keeps
                # ``inventory_items.reserved`` equal to the sum of ACTIVE reservations.
                session.add(
                    StockReservation(
                        id=stable_id("reservation", line.sku),
                        sku=line.sku,
                        quantity=reserved,
                        status="ACTIVE",
                        idempotency_key=f"seed:reservation:{line.sku}",
                    )
                )
        elif (existing.on_hand, existing.reserved) != (on_hand, reserved):
            raise ValueError(f"Scenarios disagree about the stock of {line.sku}.")

    session.add(
        Case(
            id=case_id,
            case_number=case_number,
            customer_id=customer_id,
            order_id=order_id,
            state="INTAKE",
            state_version=1,
            language=spec.language,
            policy_version=POLICY_VERSION,
        )
    )
    await session.flush()
    session.add(
        CaseEvent(
            id=stable_id(name, "event", "1"),
            case_id=case_id,
            sequence=1,
            event_type="case.created",
            actor_type="system",
            actor_id="seed",
            correlation_id=f"seed:{name}",
            payload={"scenario": name, "summary": spec.summary},
            occurred_at=now,
        )
    )
    await session.flush()

    return ScenarioIds(
        name=name,
        customer_id=customer_id,
        order_id=order_id,
        order_number=order_number,
        case_id=case_id,
        case_number=case_number,
        payment_id=payment_id,
        line_ids=tuple(line_ids),
        skus=tuple(line.sku for line in spec.lines),
    )


async def load_scenarios(
    engine: AsyncEngine,
    app_env: str,
    names: Sequence[str] | None = None,
    *,
    reset: bool = True,
    now: datetime = SCENARIO_NOW,
) -> dict[str, ScenarioIds]:
    """Reset (optional) and load the named scenarios, or all of them."""
    _require_environment(app_env)
    selected = list(names) if names else list(SCENARIOS)
    unknown = [name for name in selected if name not in SCENARIOS]
    if unknown:
        raise KeyError(f"Unknown scenario(s): {', '.join(unknown)}")
    if reset:
        await reset_database(engine, app_env)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    loaded: dict[str, ScenarioIds] = {}
    async with factory() as session, session.begin():
        for name in selected:
            loaded[name] = await seed_scenario(session, name, app_env, now=now)
    return loaded


def _main(argv: Sequence[str] | None = None) -> int:
    from resolveflow_api.config import get_settings
    from resolveflow_api.db import engine

    parser = argparse.ArgumentParser(prog="python -m resolveflow_api.seed")
    parser.add_argument("command", choices=["reset", "load", "list"])
    parser.add_argument("scenarios", nargs="*")
    args = parser.parse_args(argv)
    settings = get_settings()

    if args.command == "list":
        for spec in SCENARIOS.values():
            print(f"{spec.name:24} {spec.summary}")
        return 0

    async def run() -> None:
        if args.command == "reset":
            await reset_database(engine, settings.app_env)
            print("Business tables emptied.")
        else:
            loaded = await load_scenarios(
                engine, settings.app_env, args.scenarios or None, now=datetime.now(UTC)
            )
            for ids in loaded.values():
                print(f"loaded {ids.name:24} order={ids.order_number} case={ids.case_number}")
        await engine.dispose()

    try:
        asyncio.run(run())
    except SeedNotAllowedError as error:
        print(error)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
