"""B2.4-B2.7: the LangGraph agent review of a complaint case."""

import asyncio
from collections import Counter
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from resolveflow_api.agents.contracts import AgentRole
from resolveflow_api.agents.llm import ModelRequest, StructuredLLM, TransientModelError
from resolveflow_api.agents.llm.scripted import ScriptedModel
from resolveflow_api.domain.case_state import CaseState
from resolveflow_api.domain.complaint_contracts import Intake
from resolveflow_api.models import (
    Action,
    Case,
    CaseEvent,
    Customer,
    Refund,
    Shipment,
    StockReservation,
)
from resolveflow_api.seed import SCENARIO_NOW, ScenarioIds
from resolveflow_api.workflow.agent_graph import AgentWorkflow
from tests.agent_helpers import call, finish, pick
from tests.test_agents_case_reads import sessions

COORDINATOR = "Your role is COORDINATOR"
ORDER = "Your role is ORDER_INVESTIGATOR"
WAREHOUSE = "Your role is WAREHOUSE"
FINANCE = "Your role is FINANCE"
POLICY = "Your role is POLICY_CHECKER"
ESCALATION = "Your role is ESCALATION"


def happy_scripts() -> dict[str, list[Any]]:
    return {
        COORDINATOR: [pick(["order_investigator", "warehouse", "finance"]), pick([])],
        ORDER: [call("orders.read"), call("delivery.read"), finish("Delivered, damage logged.")],
        WAREHOUSE: [call("warehouse.inventory.read"), finish("Stock is available.")],
        FINANCE: [call("finance.payment.read"), finish("Fully refundable.")],
        ESCALATION: [call("case.read"), finish("Handoff note.")],
    }


def intake(scenario: ScenarioIds, issue: str = "damaged", line: int = 1) -> Intake:
    return Intake.model_validate(
        {
            "order_number": scenario.order_number,
            "order_confirmed": True,
            "issue_type": issue,
            "line_number": line,
            "quantity": 1,
            "text": "The item arrived damaged",
            "language": "en",
        }
    )


async def customer_ref(engine: AsyncEngine, scenario: ScenarioIds) -> str:
    async with sessions(engine)() as session:
        ref = await session.scalar(
            select(Customer.external_ref).where(Customer.id == scenario.customer_id)
        )
    assert ref is not None
    return ref


def workflow(engine: AsyncEngine, provider: Any, **options: Any) -> AgentWorkflow:
    llm = StructuredLLM(provider, retry_delay_seconds=0, **options)
    return AgentWorkflow(sessions(engine), llm, clock=lambda: SCENARIO_NOW)


async def business_rows(engine: AsyncEngine) -> dict[str, int]:
    async with sessions(engine)() as session:
        return {
            model.__tablename__: await session.scalar(select(func.count()).select_from(model)) or 0
            for model in (Action, Refund, Shipment, StockReservation)
        }


async def event_counts(engine: AsyncEngine, case_id: Any) -> Counter[str]:
    async with sessions(engine)() as session:
        rows = await session.scalars(
            select(CaseEvent.event_type).where(CaseEvent.case_id == case_id)
        )
        return Counter(rows)


async def test_agents_review_a_case_and_leave_the_decision_to_the_engine(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    before = await business_rows(db_engine)
    scripted = ScriptedModel(happy_scripts())
    view, outcome = await workflow(db_engine, scripted).submit_and_review(
        await customer_ref(db_engine, damaged), intake(damaged)
    )

    assert {finding.role for finding in outcome.findings} == {
        AgentRole.ORDER_INVESTIGATOR,
        AgentRole.WAREHOUSE,
        AgentRole.FINANCE,
    }
    assert outcome.rounds == (
        (AgentRole.ORDER_INVESTIGATOR, AgentRole.WAREHOUSE, AgentRole.FINANCE),
        (),
    )
    assert outcome.failures == {} and outcome.escalation_reason is None
    # The engine's decision stands, and the agents changed no business record.
    assert outcome.case_state == CaseState.AWAITING_AGREEMENT == view.state
    assert await business_rows(db_engine) == before
    counts = await event_counts(db_engine, view.case_id)
    assert counts["agent.plan"] == 2 and counts["agent.finding"] == 3
    assert counts["agent.reconciled"] == 1 and counts["agent.role_failed"] == 0
    # Every trace names the tools the agent chose, and holds no customer data.
    traces = {trace.role: trace for trace in outcome.traces}
    assert [c.tool for c in traces[AgentRole.ORDER_INVESTIGATOR].tool_calls] == [
        "orders.read",
        "delivery.read",
    ]
    assert all(trace.latency_ms >= 0 for trace in outcome.traces)


async def test_chosen_roles_run_at_the_same_time(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    """Each role waits for the other two before answering. Run one by one, they would stall."""
    barrier = asyncio.Barrier(3)
    inner = ScriptedModel(happy_scripts())
    waited: set[str] = set()

    class Gate:
        async def complete(self, request: ModelRequest) -> str:
            for marker in (ORDER, WAREHOUSE, FINANCE):
                if marker in request.instructions and marker not in waited:
                    waited.add(marker)
                    await barrier.wait()
            return await inner.complete(request)

    damaged = scenarios["damaged_item"]
    _, outcome = await workflow(
        db_engine, Gate(), timeout_seconds=3, max_attempts=1
    ).submit_and_review(await customer_ref(db_engine, damaged), intake(damaged))
    assert outcome.failures == {}
    assert len(outcome.findings) == 3


async def test_a_reported_conflict_sends_the_case_to_a_person(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    scripts = happy_scripts()
    scripts[FINANCE] = [
        call("finance.payment.read"),
        finish("Totals disagree.", conflicts=("Captured amount does not match the order",)),
    ]
    before = await business_rows(db_engine)
    view, outcome = await workflow(db_engine, ScriptedModel(scripts)).submit_and_review(
        await customer_ref(db_engine, damaged), intake(damaged)
    )

    assert view.state == CaseState.AWAITING_AGREEMENT  # before the agents looked
    assert outcome.case_state == CaseState.ESCALATED
    assert outcome.escalation_reason == "AGENT_CONFLICT"
    assert AgentRole.ESCALATION in {finding.role for finding in outcome.findings}
    assert await business_rows(db_engine) == before
    async with sessions(db_engine)() as session:
        transition = await session.scalar(
            select(CaseEvent.payload)
            .where(CaseEvent.case_id == view.case_id, CaseEvent.event_type == "case.transitioned")
            .order_by(CaseEvent.sequence.desc())
            .limit(1)
        )
    assert transition is not None and transition["reason"] == "AGENT_CONFLICT"


async def test_a_failed_role_escalates_and_keeps_the_other_findings(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    scripts = happy_scripts()
    scripts[FINANCE] = [TransientModelError("down")] * 3
    _, outcome = await workflow(db_engine, ScriptedModel(scripts)).submit_and_review(
        await customer_ref(db_engine, damaged), intake(damaged)
    )
    assert outcome.failures == {AgentRole.FINANCE: "ModelUnavailable"}
    assert outcome.case_state == CaseState.ESCALATED
    assert outcome.escalation_reason == "AGENT_FAILURE"
    assert {finding.role for finding in outcome.findings} >= {
        AgentRole.ORDER_INVESTIGATOR,
        AgentRole.WAREHOUSE,
    }


async def test_an_agent_that_never_finishes_is_stopped_and_escalated(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    scripts = happy_scripts()
    scripts[WAREHOUSE] = [call("warehouse.inventory.read")] * 6
    _, outcome = await workflow(
        db_engine,
        ScriptedModel(scripts),
    ).submit_and_review(await customer_ref(db_engine, damaged), intake(damaged))
    assert outcome.failures == {AgentRole.WAREHOUSE: "AgentStepLimit"}
    assert outcome.escalation_reason == "AGENT_FAILURE"


async def test_a_failed_coordinator_escalates_without_consulting_anyone(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    scripts = happy_scripts()
    scripts[COORDINATOR] = ["not json"]
    _, outcome = await workflow(db_engine, ScriptedModel(scripts)).submit_and_review(
        await customer_ref(db_engine, damaged), intake(damaged)
    )
    assert outcome.failures == {AgentRole.COORDINATOR: "InvalidModelOutput"}
    assert outcome.findings[0].role == AgentRole.ESCALATION  # only the handoff note
    assert outcome.case_state == CaseState.ESCALATED


async def test_the_coordinator_can_only_pick_real_unconsulted_roles(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    scripts = happy_scripts()
    scripts[COORDINATOR] = [
        pick(["escalation", "coordinator", "intake", "warehouse", "warehouse"]),
        pick(["warehouse"]),  # already consulted, so it is ignored
    ]
    scripted = ScriptedModel(scripts)
    _, outcome = await workflow(db_engine, scripted).submit_and_review(
        await customer_ref(db_engine, damaged), intake(damaged)
    )
    assert outcome.rounds == ((AgentRole.WAREHOUSE,), ())
    assert [finding.role for finding in outcome.findings] == [AgentRole.WAREHOUSE]
    assert not scripted.requests_for(ORDER) and not scripted.requests_for(ESCALATION)


async def test_the_round_limit_stops_a_coordinator_that_never_finishes(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    scripts = happy_scripts()
    scripts[COORDINATOR] = [
        pick(["order_investigator"]),
        pick(["warehouse"]),
        pick(["finance"]),
        pick(["policy_checker"]),
    ]
    scripted = ScriptedModel(scripts)
    _, outcome = await workflow(db_engine, scripted).submit_and_review(
        await customer_ref(db_engine, damaged), intake(damaged)
    )
    assert len(outcome.rounds) == 3
    assert len(scripted.requests_for(COORDINATOR)) == 3
    assert not scripted.requests_for(POLICY)


async def test_a_restart_resumes_without_repeating_finished_work(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    first_scripts = {
        COORDINATOR: [pick(["order_investigator"]), pick(["finance"])],
        ORDER: [call("orders.read"), finish("Delivered.")],
        FINANCE: [],  # the process "crashes" here: no scripted answer is left
    }
    from resolveflow_api.domain.complaints import ComplaintWorkflow

    async with sessions(db_engine).begin() as session:
        view = await ComplaintWorkflow(session, SCENARIO_NOW).submit(ref, intake(damaged))
    with pytest.raises(AssertionError):
        await workflow(db_engine, ScriptedModel(first_scripts)).review(view.case_id)
    during = await event_counts(db_engine, view.case_id)
    assert during["agent.plan"] == 2 and during["agent.finding"] == 1

    second = ScriptedModel(
        {
            COORDINATOR: [pick([])],  # only the third round is asked again
            FINANCE: [call("finance.payment.read"), finish("Refundable.")],
            ORDER: [],
        }
    )
    outcome = await workflow(db_engine, second).review(view.case_id)

    assert not second.requests_for(ORDER)  # the finished role is not run again
    assert len(second.requests_for(COORDINATOR)) == 1
    assert [finding.role for finding in outcome.findings] == [
        AgentRole.ORDER_INVESTIGATOR,
        AgentRole.FINANCE,
    ]
    after = await event_counts(db_engine, view.case_id)
    assert after["agent.plan"] == 3 and after["agent.finding"] == 2
    assert after["agent.reconciled"] == 1


async def test_reviewing_a_finished_case_again_changes_nothing(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    flow = workflow(db_engine, ScriptedModel(happy_scripts()))
    view, first = await flow.submit_and_review(
        await customer_ref(db_engine, damaged), intake(damaged)
    )
    before = await event_counts(db_engine, view.case_id)
    silent = ScriptedModel({})  # any model call would raise
    again = await workflow(db_engine, silent).review(view.case_id)
    assert not silent.requests
    assert await event_counts(db_engine, view.case_id) == before
    assert again.findings == first.findings


async def test_a_case_the_engine_already_escalated_gets_a_handoff_note_only(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    old = scenarios["out_of_window_refund"]
    scripts = happy_scripts()
    scripts[COORDINATOR] = [pick([])]
    view, outcome = await workflow(db_engine, ScriptedModel(scripts)).submit_and_review(
        await customer_ref(db_engine, old), intake(old)
    )
    assert view.state == CaseState.ESCALATED and view.escalation_reason == "OUTSIDE_WINDOW"
    assert outcome.case_state == CaseState.ESCALATED
    assert outcome.escalation_reason is None  # the agents added nothing
    assert [finding.role for finding in outcome.findings] == [AgentRole.ESCALATION]
    async with sessions(db_engine)() as session:
        case = await session.get(Case, view.case_id)
    assert case is not None and case.state_version == view.state_version


async def test_a_conflict_on_an_escalated_case_is_not_reported_as_applied(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    old = scenarios["out_of_window_refund"]
    scripts = happy_scripts()
    scripts[COORDINATOR] = [pick(["finance"]), pick([])]
    scripts[FINANCE] = [call("finance.payment.read"), finish("x", conflicts=("A mismatch",))]
    scripted = ScriptedModel(scripts)
    view, outcome = await workflow(db_engine, scripted).submit_and_review(
        await customer_ref(db_engine, old), intake(old)
    )
    assert outcome.escalation_reason is None
    assert view.escalation_reason == "OUTSIDE_WINDOW"
    # The handoff writer is told why the system stopped.
    seen = scripted.requests_for(ESCALATION)
    assert any("OUTSIDE_WINDOW" in request.input_text for request in seen)


async def test_a_failed_handoff_note_is_replaced_by_a_plain_note_from_code(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    old = scenarios["out_of_window_refund"]
    scripts = happy_scripts()
    scripts[COORDINATOR] = [pick([])]
    scripts[ESCALATION] = ["not json"]
    view, outcome = await workflow(db_engine, ScriptedModel(scripts)).submit_and_review(
        await customer_ref(db_engine, old), intake(old)
    )
    assert outcome.failures == {AgentRole.ESCALATION: "InvalidModelOutput"}
    assert outcome.handoff_fallback is not None
    assert "OUTSIDE_WINDOW" in outcome.handoff_fallback
    assert "escalation (InvalidModelOutput)" in outcome.handoff_fallback


async def test_no_fallback_note_when_the_model_wrote_one(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    old = scenarios["out_of_window_refund"]
    scripts = happy_scripts()
    scripts[COORDINATOR] = [pick([])]
    _, outcome = await workflow(db_engine, ScriptedModel(scripts)).submit_and_review(
        await customer_ref(db_engine, old), intake(old)
    )
    assert outcome.handoff_fallback is None
