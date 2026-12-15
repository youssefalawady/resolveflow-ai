"""B2.1: agent read tools are bound to one stored case."""

import json
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from resolveflow_api.agents.case_reads import CaseReadError, bind_case_tools
from resolveflow_api.agents.contracts import AgentRole
from resolveflow_api.agents.tools import ReadTool, ToolDeniedError
from resolveflow_api.domain.complaint_contracts import Intake
from resolveflow_api.domain.complaints import ComplaintWorkflow
from resolveflow_api.models import Customer
from resolveflow_api.seed import SCENARIO_NOW, ScenarioIds


def sessions(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def open_case(
    engine: AsyncEngine, scenario: ScenarioIds, issue_type: str, line_number: int
) -> UUID:
    """Create a real case through the A3 workflow, as a customer would."""
    async with sessions(engine)() as session:
        customer_ref = await session.scalar(
            select(Customer.external_ref).where(Customer.id == scenario.customer_id)
        )
    assert customer_ref is not None
    intake = Intake.model_validate(
        {
            "order_number": scenario.order_number,
            "order_confirmed": True,
            "issue_type": issue_type,
            "line_number": line_number,
            "quantity": 1,
            "text": "The item has a problem",
            "language": "en",
        }
    )
    async with sessions(engine).begin() as session:
        view = await ComplaintWorkflow(session, SCENARIO_NOW).submit(customer_ref, intake)
    return view.case_id


async def read(
    engine: AsyncEngine, case_id: UUID, role: AgentRole, tool: ReadTool
) -> dict[str, Any]:
    async with sessions(engine)() as session:
        tools = await bind_case_tools(session, case_id, role)
        result = await tools.call(tool.value)
    assert isinstance(result, dict)
    return result


async def test_each_role_reads_its_own_case_records(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    case_id = await open_case(db_engine, damaged, "damaged", 1)
    investigator, warehouse, finance = (
        AgentRole.ORDER_INVESTIGATOR,
        AgentRole.WAREHOUSE,
        AgentRole.FINANCE,
    )

    order = await read(db_engine, case_id, investigator, ReadTool.ORDER_READ)
    assert order["order"]["order_number"] == damaged.order_number
    assert [line["sku"] for line in order["order"]["lines"]] == list(damaged.skus)

    delivery = await read(db_engine, case_id, investigator, ReadTool.DELIVERY_READ)
    assert delivery["delivery"]["status"] == "DELIVERED"
    assert delivery["delivery"]["carrier_damage_event"] is True

    inventory = await read(db_engine, case_id, warehouse, ReadTool.INVENTORY_READ)
    assert inventory["inventory"]["sku"] == damaged.skus[0]

    payments = await read(db_engine, case_id, finance, ReadTool.PAYMENT_READ)
    assert [payment["id"] for payment in payments["payments"]] == [str(damaged.payment_id)]

    case = await read(db_engine, case_id, AgentRole.COORDINATOR, ReadTool.CASE_READ)
    assert case["case"]["case_id"] == str(case_id)
    assert case["case"]["state"] == "AWAITING_AGREEMENT"
    assert case["issue"]["issue_type"] == "damaged"
    assert case["issue"]["quantity"] == 1

    evidence = await read(db_engine, case_id, AgentRole.ESCALATION, ReadTool.EVIDENCE_READ)
    assert [row["kind"] for row in evidence["evidence"]] == ["policy_facts"]

    decision = await read(
        db_engine, case_id, AgentRole.POLICY_CHECKER, ReadTool.POLICY_DECISION_READ
    )
    assert decision["decision"]["reason_codes"] == ["REMEDY_ELIGIBLE"]
    assert decision["evidence_id"] == evidence["evidence"][0]["evidence_id"]


async def test_tools_never_reach_another_case(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged, missing = scenarios["damaged_item"], scenarios["missing_item"]
    damaged_case = await open_case(db_engine, damaged, "damaged", 1)
    missing_case = await open_case(db_engine, missing, "missing_item", 2)

    for case_id, scenario in ((damaged_case, damaged), (missing_case, missing)):
        other = missing if scenario is damaged else damaged
        mine = await read(db_engine, case_id, AgentRole.ORDER_INVESTIGATOR, ReadTool.ORDER_READ)
        assert mine["order"]["order_number"] == scenario.order_number
        payments = await read(db_engine, case_id, AgentRole.FINANCE, ReadTool.PAYMENT_READ)
        assert [payment["id"] for payment in payments["payments"]] == [str(scenario.payment_id)]
        inventory = await read(db_engine, case_id, AgentRole.WAREHOUSE, ReadTool.INVENTORY_READ)
        assert inventory["inventory"]["sku"] == scenario.skus[0 if scenario is damaged else 1]

        everything = json.dumps(
            [
                await read(db_engine, case_id, role, tool)
                for role, tool in (
                    (AgentRole.ORDER_INVESTIGATOR, ReadTool.ORDER_READ),
                    (AgentRole.ORDER_INVESTIGATOR, ReadTool.DELIVERY_READ),
                    (AgentRole.FINANCE, ReadTool.PAYMENT_READ),
                    (AgentRole.COORDINATOR, ReadTool.EVIDENCE_READ),
                    (AgentRole.POLICY_CHECKER, ReadTool.POLICY_DECISION_READ),
                )
            ]
        )
        assert other.order_number not in everything
        assert str(other.payment_id) not in everything
        assert str(other.order_id) not in everything


async def test_inventory_follows_the_complained_line(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    missing = scenarios["missing_item"]
    case_id = await open_case(db_engine, missing, "missing_item", 2)
    inventory = await read(db_engine, case_id, AgentRole.WAREHOUSE, ReadTool.INVENTORY_READ)
    assert inventory["inventory"]["sku"] == missing.skus[1]


async def test_outputs_hide_customer_and_payment_method_details(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    case_id = await open_case(db_engine, scenarios["damaged_item"], "damaged", 1)
    async with sessions(db_engine)() as session:
        customer_ref = await session.scalar(select(Customer.external_ref))
    text = json.dumps(
        [
            await read(db_engine, case_id, AgentRole.ORDER_INVESTIGATOR, ReadTool.ORDER_READ),
            await read(db_engine, case_id, AgentRole.FINANCE, ReadTool.PAYMENT_READ),
        ]
    )
    assert customer_ref is not None and customer_ref not in text
    for hidden in ("customer_id", "customer_external_ref", "method_masked"):
        assert hidden not in text


async def test_bound_tools_still_enforce_the_role_scope(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    case_id = await open_case(db_engine, scenarios["damaged_item"], "damaged", 1)
    async with sessions(db_engine)() as session:
        finance = await bind_case_tools(session, case_id, AgentRole.FINANCE)
        assert finance.available == (ReadTool.PAYMENT_READ,)
        for name in ("orders.read", "warehouse.inventory.read", "finance.refund.create"):
            with pytest.raises(ToolDeniedError):
                await finance.call(name)
        intake = await bind_case_tools(session, case_id, AgentRole.INTAKE)
        assert intake.available == ()


async def test_case_without_an_issue_returns_empty_line_reads(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    seeded = scenarios["damaged_item"]  # the seed creates a case with no complaint intake
    inventory = await read(db_engine, seeded.case_id, AgentRole.WAREHOUSE, ReadTool.INVENTORY_READ)
    assert inventory == {"inventory": None}
    decision = await read(
        db_engine, seeded.case_id, AgentRole.POLICY_CHECKER, ReadTool.POLICY_DECISION_READ
    )
    assert decision == {"decision": None}
    case = await read(db_engine, seeded.case_id, AgentRole.COORDINATOR, ReadTool.CASE_READ)
    assert case["issue"] is None


async def test_unknown_case_cannot_be_bound(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    del scenarios
    async with sessions(db_engine)() as session:
        with pytest.raises(CaseReadError):
            await bind_case_tools(session, uuid4(), AgentRole.COORDINATOR)
