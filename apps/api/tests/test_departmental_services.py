from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from resolveflow_api.actions import (
    ACTION_IN_PROGRESS,
    ACTION_OUTCOME_UNKNOWN,
    ACTION_PLANNED,
    ACTION_SUCCEEDED,
    ActionLedger,
    IdempotencyConflictError,
    InvalidActionTransitionError,
    MutationAuthorization,
    get_action_status,
)
from resolveflow_api.departments.capabilities import (
    Capability,
    CapabilityDeniedError,
    DepartmentRole,
    capabilities_for,
)
from resolveflow_api.departments.delivery import DeliveryDepartment
from resolveflow_api.departments.finance import FinanceDepartment, RefundScope
from resolveflow_api.departments.orders import OrderDepartment
from resolveflow_api.departments.warehouse import WarehouseDepartment
from resolveflow_api.failures import (
    FailureInjectionNotAllowedError,
    FailureInjector,
    FailureMode,
)
from resolveflow_api.models import (
    Action,
    ActionAttempt,
    CaseEvent,
    InventoryItem,
    Payment,
    Refund,
    Shipment,
    StockReservation,
)
from resolveflow_api.seed import ScenarioIds

AUTHORIZATION = MutationAuthorization(
    decision_id="decision:test:approved",
    proposal_id="proposal:test:agreed",
)


def test_capability_registry_is_least_privilege() -> None:
    assert capabilities_for(DepartmentRole.ORDER) == {Capability.ORDER_READ}
    assert Capability.REFUND_CREATE in capabilities_for(DepartmentRole.FINANCE)
    assert Capability.STOCK_RESERVE not in capabilities_for(DepartmentRole.FINANCE)
    assert Capability.SHIPMENT_CREATE not in capabilities_for(DepartmentRole.WAREHOUSE)


def test_failure_injection_is_refused_in_production() -> None:
    with pytest.raises(FailureInjectionNotAllowedError):
        FailureInjector(
            "production",
            {"refund": [FailureMode.KNOWN_FAILURE]},
        )


@pytest.mark.asyncio
async def test_department_reads_are_scoped_by_role(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        order_service = OrderDepartment(session)
        order = await order_service.get_order(
            DepartmentRole.ORDER,
            order_number=ids.order_number,
        )
        assert order is not None
        assert order.id == ids.order_id
        assert order.lines[0].sku == "SKU-SPEAKER"
        with pytest.raises(CapabilityDeniedError):
            await order_service.get_order(
                DepartmentRole.FINANCE,
                order_number=ids.order_number,
            )

        delivery = await DeliveryDepartment(session).get_delivery(
            DepartmentRole.DELIVERY,
            order_id=ids.order_id,
        )
        assert delivery is not None
        assert delivery.status == "DELIVERED"
        assert delivery.carrier_damage_event is True


@pytest.mark.asyncio
async def test_refund_is_durable_and_idempotent(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        service = FinanceDepartment(session)
        first = await service.refund(
            DepartmentRole.FINANCE,
            case_id=ids.case_id,
            payment_id=ids.payment_id,
            order_line_id=ids.line_ids[0],
            scope=RefundScope.ITEM,
            amount_minor=50_000,
            currency="egp",
            idempotency_key="refund:damaged-item:1",
            authorization=AUTHORIZATION,
        )
        second = await service.refund(
            DepartmentRole.FINANCE,
            case_id=ids.case_id,
            payment_id=ids.payment_id,
            order_line_id=ids.line_ids[0],
            scope=RefundScope.ITEM,
            amount_minor=50_000,
            currency="EGP",
            idempotency_key="refund:damaged-item:1",
            authorization=AUTHORIZATION,
        )

        assert first.state == ACTION_SUCCEEDED
        assert second.state == ACTION_SUCCEEDED
        assert second.reused is True
        assert second.action_id == first.action_id
        assert second.attempt_count == 1
        assert await session.scalar(select(func.count()).select_from(Refund)) == 1
        payment = await session.get(Payment, ids.payment_id)
        assert payment is not None
        assert payment.refunded_minor == 50_000
        assert payment.status == "REFUNDED_PARTIAL"


@pytest.mark.asyncio
async def test_same_key_cannot_describe_a_different_refund(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        service = FinanceDepartment(session)
        arguments = {
            "role": DepartmentRole.FINANCE,
            "case_id": ids.case_id,
            "payment_id": ids.payment_id,
            "scope": RefundScope.ORDER,
            "currency": "EGP",
            "idempotency_key": "refund:conflict",
            "authorization": AUTHORIZATION,
        }
        await service.refund(amount_minor=10_000, **arguments)
        with pytest.raises(IdempotencyConflictError):
            await service.refund(amount_minor=20_000, **arguments)


@pytest.mark.asyncio
async def test_refund_above_captured_balance_is_a_known_failure(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        outcome = await FinanceDepartment(session).refund(
            DepartmentRole.FINANCE,
            case_id=ids.case_id,
            payment_id=ids.payment_id,
            amount_minor=999_999,
            scope=RefundScope.ORDER,
            currency="EGP",
            idempotency_key="refund:too-large",
            authorization=AUTHORIZATION,
        )
        assert outcome.state == "FAILED_KNOWN"
        assert outcome.error_code == "REFUND_EXCEEDS_AVAILABLE"
        assert await session.scalar(select(func.count()).select_from(Refund)) == 0


@pytest.mark.asyncio
async def test_refund_rejects_a_line_from_another_order(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    damaged = scenarios["damaged_item"]
    other = scenarios["missing_item"]
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        outcome = await FinanceDepartment(session).refund(
            DepartmentRole.FINANCE,
            case_id=damaged.case_id,
            payment_id=damaged.payment_id,
            order_line_id=other.line_ids[0],
            scope=RefundScope.ITEM,
            amount_minor=10_000,
            currency="EGP",
            idempotency_key="refund:wrong-line",
            authorization=AUTHORIZATION,
        )
        assert outcome.state == "FAILED_KNOWN"
        assert outcome.error_code == "ORDER_LINE_MISMATCH"
        assert await session.scalar(select(func.count()).select_from(Refund)) == 0


@pytest.mark.asyncio
async def test_reserve_and_release_update_inventory_once(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        service = WarehouseDepartment(session)
        before = await service.get_inventory(
            DepartmentRole.WAREHOUSE,
            sku="SKU-SPEAKER",
        )
        assert before is not None
        reservation = await service.reserve(
            DepartmentRole.WAREHOUSE,
            case_id=ids.case_id,
            sku="SKU-SPEAKER",
            quantity=1,
            idempotency_key="reserve:damaged-item:1",
            authorization=AUTHORIZATION,
        )
        duplicate = await service.reserve(
            DepartmentRole.WAREHOUSE,
            case_id=ids.case_id,
            sku="SKU-SPEAKER",
            quantity=1,
            idempotency_key="reserve:damaged-item:1",
            authorization=AUTHORIZATION,
        )
        assert reservation.state == ACTION_SUCCEEDED
        assert duplicate.reused is True
        assert await session.scalar(select(func.count()).select_from(StockReservation)) == 2

        reservation_id = uuid.UUID(str(reservation.result["reservation_id"]))
        released = await service.release(
            DepartmentRole.WAREHOUSE,
            case_id=ids.case_id,
            reservation_id=reservation_id,
            idempotency_key="release:damaged-item:1",
            authorization=AUTHORIZATION,
            compensates_action_id=reservation.action_id,
        )
        released_again = await service.release(
            DepartmentRole.WAREHOUSE,
            case_id=ids.case_id,
            reservation_id=reservation_id,
            idempotency_key="release:damaged-item:1",
            authorization=AUTHORIZATION,
            compensates_action_id=reservation.action_id,
        )
        assert released.state == ACTION_SUCCEEDED
        assert released_again.reused is True
        item = await session.get(InventoryItem, "SKU-SPEAKER")
        assert item is not None
        assert item.reserved == before.reserved


@pytest.mark.asyncio
async def test_reserve_rejects_unavailable_stock(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["low_stock_replacement"]
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        outcome = await WarehouseDepartment(session).reserve(
            DepartmentRole.WAREHOUSE,
            case_id=ids.case_id,
            sku="SKU-KETTLE-PRO",
            quantity=1,
            idempotency_key="reserve:no-stock",
            authorization=AUTHORIZATION,
        )
        assert outcome.state == "FAILED_KNOWN"
        assert outcome.error_code == "INSUFFICIENT_STOCK"


@pytest.mark.asyncio
async def test_replacement_shipment_consumes_reservation_once(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        warehouse = WarehouseDepartment(session)
        reserved = await warehouse.reserve(
            DepartmentRole.WAREHOUSE,
            case_id=ids.case_id,
            sku="SKU-SPEAKER",
            quantity=1,
            idempotency_key="reserve:shipment:1",
            authorization=AUTHORIZATION,
        )
        reservation_id = uuid.UUID(str(reserved.result["reservation_id"]))
        delivery = DeliveryDepartment(session)
        shipment = await delivery.create_replacement_shipment(
            DepartmentRole.DELIVERY,
            case_id=ids.case_id,
            order_id=ids.order_id,
            reservation_id=reservation_id,
            idempotency_key="shipment:replacement:1",
            authorization=AUTHORIZATION,
        )
        duplicate = await delivery.create_replacement_shipment(
            DepartmentRole.DELIVERY,
            case_id=ids.case_id,
            order_id=ids.order_id,
            reservation_id=reservation_id,
            idempotency_key="shipment:replacement:1",
            authorization=AUTHORIZATION,
        )
        assert shipment.state == ACTION_SUCCEEDED
        assert duplicate.reused is True
        assert await session.scalar(select(func.count()).select_from(Shipment)) == 1
        reservation = await session.get(StockReservation, reservation_id)
        item = await session.get(InventoryItem, "SKU-SPEAKER")
        assert reservation is not None
        assert item is not None
        assert reservation.status == "CONSUMED"
        assert item.on_hand == 4
        assert item.reserved == 0


@pytest.mark.asyncio
async def test_timeout_is_retryable_and_records_two_attempts(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    failures = FailureInjector("test", {"refund": [FailureMode.TIMEOUT]})
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        service = FinanceDepartment(session, failures=failures)
        kwargs = {
            "role": DepartmentRole.FINANCE,
            "case_id": ids.case_id,
            "payment_id": ids.payment_id,
            "amount_minor": 10_000,
            "scope": RefundScope.ORDER,
            "currency": "EGP",
            "idempotency_key": "refund:timeout",
            "authorization": AUTHORIZATION,
        }
        timed_out = await service.refund(**kwargs)
        succeeded = await service.refund(**kwargs)
        assert timed_out.state == ACTION_PLANNED
        assert timed_out.error_code == "INJECTED_TIMEOUT"
        assert succeeded.state == ACTION_SUCCEEDED
        assert succeeded.attempt_count == 2
        assert await session.scalar(select(func.count()).select_from(Refund)) == 1
        assert await session.scalar(select(func.count()).select_from(ActionAttempt)) == 2


@pytest.mark.asyncio
async def test_known_failure_never_applies_the_business_effect(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    failures = FailureInjector("test", {"reserve_stock": [FailureMode.KNOWN_FAILURE]})
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        service = WarehouseDepartment(session, failures=failures)
        kwargs = {
            "role": DepartmentRole.WAREHOUSE,
            "case_id": ids.case_id,
            "sku": "SKU-SPEAKER",
            "quantity": 1,
            "idempotency_key": "reserve:known-failure",
            "authorization": AUTHORIZATION,
        }
        failed = await service.reserve(**kwargs)
        repeated = await service.reserve(**kwargs)
        assert failed.state == "FAILED_KNOWN"
        assert repeated.state == "FAILED_KNOWN"
        assert repeated.attempt_count == 1
        assert repeated.reused is True


@pytest.mark.asyncio
async def test_uncertain_refund_is_reconciled_without_duplicate_effect(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    failures = FailureInjector("test", {"refund": [FailureMode.UNCERTAIN_OUTCOME]})
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        service = FinanceDepartment(session, failures=failures)
        kwargs = {
            "role": DepartmentRole.FINANCE,
            "case_id": ids.case_id,
            "payment_id": ids.payment_id,
            "amount_minor": 10_000,
            "scope": RefundScope.ORDER,
            "currency": "EGP",
            "idempotency_key": "refund:uncertain",
            "authorization": AUTHORIZATION,
        }
        uncertain = await service.refund(**kwargs)
        assert uncertain.state == ACTION_OUTCOME_UNKNOWN

    # A new session represents a process restart. It must inspect the business
    # record by idempotency key rather than execute a second refund.
    async with factory() as session, session.begin():
        reconciled = await FinanceDepartment(session).refund(**kwargs)
        assert reconciled.state == ACTION_SUCCEEDED
        assert reconciled.attempt_count == 1
        assert reconciled.reused is True
        assert await session.scalar(select(func.count()).select_from(Refund)) == 1
        assert await session.scalar(select(func.count()).select_from(ActionAttempt)) == 1


@pytest.mark.asyncio
async def test_concurrent_duplicate_refund_has_one_effect(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    kwargs = {
        "role": DepartmentRole.FINANCE,
        "case_id": ids.case_id,
        "payment_id": ids.payment_id,
        "amount_minor": 10_000,
        "scope": RefundScope.ORDER,
        "currency": "EGP",
        "idempotency_key": "refund:concurrent",
        "authorization": AUTHORIZATION,
    }

    async def run_once() -> str:
        async with factory() as session, session.begin():
            outcome = await FinanceDepartment(session).refund(**kwargs)
            return outcome.state

    states = await asyncio.gather(run_once(), run_once())
    assert states == [ACTION_SUCCEEDED, ACTION_SUCCEEDED]
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(Refund)) == 1
        assert await session.scalar(select(func.count()).select_from(Action)) == 1
        assert await session.scalar(select(func.count()).select_from(ActionAttempt)) == 1


def test_invalid_action_transition_is_rejected() -> None:
    action = Action(
        case_id=uuid.uuid4(),
        action_type="refund",
        idempotency_key="transition:test",
        params={},
        params_hash="0" * 64,
        state=ACTION_SUCCEEDED,
        attempt_count=1,
    )
    with pytest.raises(InvalidActionTransitionError):
        ActionLedger.transition(action, ACTION_IN_PROGRESS)


async def test_refund_after_a_read_in_the_same_session_cannot_exceed_captured(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    kwargs = {
        "role": DepartmentRole.FINANCE,
        "case_id": ids.case_id,
        "payment_id": ids.payment_id,
        "amount_minor": 100_000,
        "scope": RefundScope.ORDER,
        "currency": "EGP",
        "authorization": AUTHORIZATION,
    }
    async with factory() as first:
        held = await first.get(Payment, ids.payment_id)  # stays in the identity map
        async with factory() as other, other.begin():
            await FinanceDepartment(other).refund(idempotency_key="refund:other", **kwargs)
        outcome = await FinanceDepartment(first).refund(idempotency_key="refund:mine", **kwargs)
        await first.commit()

    assert held is not None
    assert outcome.error_code == "REFUND_EXCEEDS_AVAILABLE"
    async with factory() as session:
        assert await session.scalar(select(func.sum(Refund.amount_minor))) == 100_000


async def test_reserve_after_a_read_in_the_same_session_cannot_oversell(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    kwargs = {
        "role": DepartmentRole.WAREHOUSE,
        "case_id": ids.case_id,
        "sku": "SKU-SPEAKER",
        "quantity": 5,
        "authorization": AUTHORIZATION,
    }
    async with factory() as first:
        held = await first.get(InventoryItem, "SKU-SPEAKER")
        async with factory() as other, other.begin():
            await WarehouseDepartment(other).reserve(idempotency_key="reserve:other", **kwargs)
        outcome = await WarehouseDepartment(first).reserve(idempotency_key="reserve:mine", **kwargs)
        await first.commit()

    assert held is not None
    assert outcome.error_code == "INSUFFICIENT_STOCK"
    async with factory() as session:
        item = await session.get(InventoryItem, "SKU-SPEAKER")
        assert item is not None
        assert item.reserved == 5


async def test_concurrent_actions_on_one_case_get_consecutive_events(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    factory = async_sessionmaker(db_engine, expire_on_commit=False)

    async def refund(key: str) -> str:
        async with factory() as session, session.begin():
            outcome = await FinanceDepartment(session).refund(
                DepartmentRole.FINANCE,
                case_id=ids.case_id,
                payment_id=ids.payment_id,
                amount_minor=1_000,
                scope=RefundScope.ORDER,
                currency="EGP",
                idempotency_key=key,
                authorization=AUTHORIZATION,
            )
            return outcome.state

    keys = [f"refund:parallel:{number}" for number in range(5)]
    assert await asyncio.gather(*(refund(key) for key in keys)) == [ACTION_SUCCEEDED] * 5
    await refund(keys[0])  # a reused result must not add history
    async with factory() as session:
        events = (
            await session.scalars(
                select(CaseEvent)
                .where(CaseEvent.case_id == ids.case_id)
                .order_by(CaseEvent.sequence)
            )
        ).all()
    assert [event.sequence for event in events] == [1, 2, 3, 4, 5, 6]
    assert {event.event_type for event in events[1:]} == {"action.succeeded"}


async def test_action_status_can_be_queried_by_idempotency_key(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    failures = FailureInjector("test", {"refund": [FailureMode.UNCERTAIN_OUTCOME]})
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        assert await get_action_status(session, "refund:status") is None
        await FinanceDepartment(session, failures=failures).refund(
            DepartmentRole.FINANCE,
            case_id=ids.case_id,
            payment_id=ids.payment_id,
            amount_minor=1_000,
            scope=RefundScope.ORDER,
            currency="EGP",
            idempotency_key="refund:status",
            authorization=AUTHORIZATION,
        )
    async with factory() as session:
        status = await get_action_status(session, "refund:status")
    assert status is not None
    assert status.state == ACTION_OUTCOME_UNKNOWN


async def test_failed_shipment_is_compensated_by_releasing_the_reservation(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    failures = FailureInjector("test", {"create_shipment": [FailureMode.KNOWN_FAILURE]})
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        warehouse = WarehouseDepartment(session)
        reserved = await warehouse.reserve(
            DepartmentRole.WAREHOUSE,
            case_id=ids.case_id,
            sku="SKU-SPEAKER",
            quantity=1,
            idempotency_key="reserve:compensation",
            authorization=AUTHORIZATION,
        )
        reservation_id = uuid.UUID(str(reserved.result["reservation_id"]))
        shipment = await DeliveryDepartment(session, failures=failures).create_replacement_shipment(
            DepartmentRole.DELIVERY,
            case_id=ids.case_id,
            order_id=ids.order_id,
            reservation_id=reservation_id,
            idempotency_key="shipment:compensation",
            authorization=AUTHORIZATION,
        )
        released = await warehouse.release(
            DepartmentRole.WAREHOUSE,
            case_id=ids.case_id,
            reservation_id=reservation_id,
            idempotency_key="release:compensation",
            authorization=AUTHORIZATION,
            compensates_action_id=reserved.action_id,
        )
        item = await session.get(InventoryItem, "SKU-SPEAKER")

        assert shipment.state == "FAILED_KNOWN"
        assert released.state == ACTION_SUCCEEDED
        assert item is not None
        assert (item.on_hand, item.reserved) == (5, 0)
        assert await session.scalar(select(func.count()).select_from(Shipment)) == 0
        assert await session.scalar(select(func.count()).select_from(Action)) == 3


async def test_replacement_must_match_the_order(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        reserved = await WarehouseDepartment(session).reserve(
            DepartmentRole.WAREHOUSE,
            case_id=ids.case_id,
            sku="SKU-LAMP",
            quantity=1,
            idempotency_key="reserve:wrong-item",
            authorization=AUTHORIZATION,
        )
        shipment = await DeliveryDepartment(session).create_replacement_shipment(
            DepartmentRole.DELIVERY,
            case_id=ids.case_id,
            order_id=ids.order_id,
            reservation_id=uuid.UUID(str(reserved.result["reservation_id"])),
            idempotency_key="shipment:wrong-item",
            authorization=AUTHORIZATION,
        )
        assert shipment.error_code == "REPLACEMENT_NOT_IN_ORDER"


async def test_item_and_order_refunds_must_say_which_they_are(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ids = scenarios["damaged_item"]
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        service = FinanceDepartment(session)
        common = {
            "role": DepartmentRole.FINANCE,
            "case_id": ids.case_id,
            "payment_id": ids.payment_id,
            "currency": "EGP",
            "authorization": AUTHORIZATION,
        }
        with pytest.raises(ValueError):
            await service.refund(
                scope=RefundScope.ITEM, amount_minor=1_000, idempotency_key="a", **common
            )
        with pytest.raises(ValueError):
            await service.refund(
                scope=RefundScope.ORDER,
                order_line_id=ids.line_ids[0],
                amount_minor=1_000,
                idempotency_key="b",
                **common,
            )
        item = await service.refund(
            scope=RefundScope.ITEM,
            order_line_id=ids.line_ids[0],
            amount_minor=155_000,
            idempotency_key="c",
            **common,
        )
        order = await service.refund(
            scope=RefundScope.ORDER, amount_minor=155_000, idempotency_key="d", **common
        )
        assert item.error_code == "REFUND_EXCEEDS_LINE_VALUE"
        assert order.state == ACTION_SUCCEEDED
