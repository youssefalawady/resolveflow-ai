from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from resolveflow_api.models import (
    Action,
    ActionAttempt,
    Case,
    CaseEvent,
    CaseIssue,
    Evidence,
    InventoryItem,
    Order,
    OrderLine,
    Payment,
    Refund,
    Shipment,
    StockReservation,
)
from resolveflow_api.seed import (
    BUSINESS_TABLES,
    SCENARIO_NOW,
    SCENARIOS,
    ScenarioIds,
    SeedNotAllowedError,
    load_scenarios,
    reset_database,
)
from tests.conftest import API_ROOT, _require_disposable

REQUIRED_TABLES = {
    "customers",
    "orders",
    "order_lines",
    "payments",
    "refunds",
    "inventory_items",
    "stock_reservations",
    "deliveries",
    "shipments",
    "cases",
    "case_issues",
    "evidence",
    "actions",
    "action_attempts",
    "case_events",
}


def sessions(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def table_names(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as connection:
        return set(await connection.run_sync(lambda sync: inspect(sync).get_table_names()))


async def test_migrations_create_every_required_table(db_engine: AsyncEngine) -> None:
    assert await table_names(db_engine) >= REQUIRED_TABLES


def test_models_and_migrations_have_no_drift(test_database_url: str) -> None:
    """Fails when someone changes ``models.py`` without adding a migration."""
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "check"],
        cwd=API_ROOT,
        env={**os.environ, "DATABASE_URL": test_database_url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


async def test_all_scenarios_load_with_consistent_money(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    assert set(scenarios) == set(SCENARIOS)
    async with sessions(db_engine)() as session:
        for ids in scenarios.values():
            order = await session.get(Order, ids.order_id)
            payment = await session.get(Payment, ids.payment_id)
            assert order is not None and payment is not None
            lines = (
                await session.scalars(select(OrderLine).where(OrderLine.order_id == ids.order_id))
            ).all()
            expected = order.delivery_fee_minor + sum(
                line.quantity * line.unit_price_minor for line in lines
            )
            assert payment.amount_minor == expected
            assert payment.refunded_minor == 0
            case = await session.get(Case, ids.case_id)
            assert case is not None and case.state == "INTAKE"


async def snapshot(engine: AsyncEngine) -> dict[str, list[tuple[object, ...]]]:
    """Order-independent picture of every business table (ignoring server timestamps)."""
    result: dict[str, list[tuple[object, ...]]] = {}
    async with engine.connect() as connection:
        for table in BUSINESS_TABLES:
            rows = await connection.execute(text(f"SELECT * FROM {table}"))
            columns = list(rows.keys())
            keys = [
                key for key in columns if key not in {"created_at", "updated_at", "collected_at"}
            ]
            result[table] = sorted(
                (tuple(str(row._mapping[key]) for key in keys) for row in rows), key=repr
            )
    return result


async def test_seeding_is_deterministic(db_engine: AsyncEngine) -> None:
    first_ids = await load_scenarios(db_engine, "test")
    first = await snapshot(db_engine)
    second_ids = await load_scenarios(db_engine, "test")
    second = await snapshot(db_engine)
    assert first_ids == second_ids
    assert first == second
    assert sum(len(rows) for rows in first.values()) > 0


async def test_scenario_times_are_relative_to_fixed_clock(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    async with sessions(db_engine)() as session:
        order = await session.get(Order, scenarios["late_delivery"].order_id)
    assert order is not None
    assert (SCENARIO_NOW - order.promised_delivery_at).days == 3


async def test_scenarios_can_be_loaded_around_a_given_time(db_engine: AsyncEngine) -> None:
    now = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)
    ids = await load_scenarios(db_engine, "test", ["late_delivery"], now=now)
    async with async_sessionmaker(db_engine)() as session:
        order = await session.get(Order, ids["late_delivery"].order_id)
        assert order is not None
        assert (now - order.promised_delivery_at).days == 3


async def test_reset_empties_business_tables_but_keeps_schema(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    await reset_database(db_engine, "test")
    async with db_engine.connect() as connection:
        for table in BUSINESS_TABLES:
            count = (await connection.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()
            assert count == 0, table
        version = (
            await connection.execute(text("SELECT count(*) FROM alembic_version"))
        ).scalar_one()
        assert version == 1


@pytest.mark.parametrize("environment", ["production", "staging", ""])
async def test_seed_and_reset_are_refused_outside_development(
    db_engine: AsyncEngine, environment: str
) -> None:
    with pytest.raises(SeedNotAllowedError):
        await reset_database(db_engine, environment)
    with pytest.raises(SeedNotAllowedError):
        await load_scenarios(db_engine, environment)


async def test_unknown_scenario_is_rejected(db_engine: AsyncEngine) -> None:
    with pytest.raises(KeyError):
        await load_scenarios(db_engine, "test", ["does_not_exist"])


# --- database-enforced invariants ----------------------------------------------------


async def expect_integrity_error(engine: AsyncEngine, *rows: object) -> None:
    async with sessions(engine)() as session:
        session.add_all(rows)
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_refund_idempotency_key_is_unique(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    ids = scenarios["damaged_item"]

    def refund() -> Refund:
        return Refund(
            payment_id=ids.payment_id, amount_minor=1_000, currency="EGP", idempotency_key="key-1"
        )

    async with sessions(db_engine)() as session:
        session.add(refund())
        await session.commit()
    await expect_integrity_error(db_engine, refund())


async def test_payment_cannot_be_refunded_beyond_captured(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    ids = scenarios["damaged_item"]
    async with sessions(db_engine)() as session:
        payment = await session.get(Payment, ids.payment_id)
        assert payment is not None
        payment.refunded_minor = payment.amount_minor + 1
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_stock_cannot_be_reserved_beyond_on_hand(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    async with sessions(db_engine)() as session:
        item = await session.get(InventoryItem, "SKU-KETTLE")
        assert item is not None
        item.reserved = item.on_hand + 1
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_delivered_quantity_cannot_exceed_ordered(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    async with sessions(db_engine)() as session:
        line = await session.get(OrderLine, scenarios["damaged_item"].line_ids[0])
        assert line is not None
        line.delivered_quantity = line.quantity + 1
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_case_state_must_be_valid(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    async with sessions(db_engine)() as session:
        case = await session.get(Case, scenarios["damaged_item"].case_id)
        assert case is not None
        case.state = "BOGUS"
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_issue_fingerprint_is_unique_but_other_issues_on_same_order_are_allowed(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    ids = scenarios["damaged_item"]

    def issue(fingerprint: str, issue_type: str) -> CaseIssue:
        return CaseIssue(
            case_id=ids.case_id,
            order_id=ids.order_id,
            order_line_id=ids.line_ids[0],
            issue_type=issue_type,
            issue_fingerprint=fingerprint,
        )

    async with sessions(db_engine)() as session:
        session.add(issue("fp-damaged", "damaged"))
        session.add(issue("fp-late", "late"))  # different issue, same order: allowed
        await session.commit()
    await expect_integrity_error(db_engine, issue("fp-damaged", "damaged"))


async def test_case_event_sequence_is_unique_per_case(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    ids = scenarios["damaged_item"]  # the seed already wrote sequence 1
    await expect_integrity_error(
        db_engine,
        CaseEvent(
            case_id=ids.case_id,
            sequence=1,
            event_type="duplicate",
            actor_type="system",
            actor_id="test",
            payload={},
        ),
    )


async def test_action_idempotency_key_is_unique_and_attempts_are_ordered(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    ids = scenarios["damaged_item"]
    action_id = uuid.uuid4()

    def action(key: str, new_id: uuid.UUID | None = None) -> Action:
        return Action(
            id=new_id or uuid.uuid4(),
            case_id=ids.case_id,
            action_type="refund",
            idempotency_key=key,
            params={"amount_minor": 100},
            params_hash="h",
        )

    async with sessions(db_engine)() as session:
        session.add(action("act-1", action_id))
        await session.flush()
        session.add(ActionAttempt(action_id=action_id, attempt_no=1, status="STARTED"))
        await session.commit()
    await expect_integrity_error(db_engine, action("act-1"))
    await expect_integrity_error(
        db_engine, ActionAttempt(action_id=action_id, attempt_no=1, status="STARTED")
    )


async def test_reservation_and_shipment_keys_are_unique(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    ids = scenarios["damaged_item"]

    def reservation() -> StockReservation:
        return StockReservation(
            sku="SKU-SPEAKER", quantity=1, case_id=ids.case_id, idempotency_key="res-1"
        )

    async with sessions(db_engine)() as session:
        session.add(reservation())
        await session.commit()
    await expect_integrity_error(db_engine, reservation())

    def shipment(key: str) -> Shipment:
        return Shipment(
            order_id=ids.order_id,
            kind="REPLACEMENT",
            sku="SKU-SPEAKER",
            quantity=1,
            idempotency_key=key,
        )

    async with sessions(db_engine)() as session:
        session.add(shipment("ship-1"))
        await session.commit()
    await expect_integrity_error(db_engine, shipment("ship-1"))


async def test_evidence_content_is_not_duplicated_within_a_case(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    ids = scenarios["damaged_item"]

    def evidence() -> Evidence:
        return Evidence(
            case_id=ids.case_id,
            kind="delivery_status",
            source_system="delivery",
            payload={"status": "DELIVERED"},
            content_hash="abc",
            observed_at=datetime(2026, 12, 15, tzinfo=UTC),
        )

    async with sessions(db_engine)() as session:
        session.add(evidence())
        await session.commit()
    await expect_integrity_error(db_engine, evidence())


async def test_deleting_a_case_cascades_to_its_events(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    ids = scenarios["damaged_item"]
    count_events = (
        select(func.count()).select_from(CaseEvent).where(CaseEvent.case_id == ids.case_id)
    )
    async with sessions(db_engine)() as session:
        assert await session.scalar(count_events) == 1
        await session.execute(text("DELETE FROM cases WHERE id = :id"), {"id": ids.case_id})
        await session.commit()
        assert await session.scalar(count_events) == 0


async def test_low_stock_scenario_has_no_free_unit_when_everything_is_loaded(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    async with sessions(db_engine)() as session:
        item = await session.get(InventoryItem, scenarios["low_stock_replacement"].skus[0])
    assert item is not None
    assert item.on_hand - item.reserved == 0


async def test_reserved_stock_matches_active_reservations(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    async with sessions(db_engine)() as session:
        for item in (await session.scalars(select(InventoryItem))).all():
            held = await session.scalar(
                select(func.coalesce(func.sum(StockReservation.quantity), 0)).where(
                    StockReservation.sku == item.sku, StockReservation.status == "ACTIVE"
                )
            )
            assert item.reserved == held, item.sku


async def test_updated_at_moves_when_a_row_changes(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    async with sessions(db_engine)() as session:
        case = await session.get(Case, scenarios["damaged_item"].case_id)
        assert case is not None
        before = case.updated_at
        case.state = "INVESTIGATE"
        await session.commit()
        await session.refresh(case)
        assert case.updated_at > before


def test_test_fixtures_refuse_to_wipe_a_non_test_database() -> None:
    with pytest.raises(RuntimeError):
        _require_disposable("postgresql+asyncpg://user:pw@localhost/resolveflow")
