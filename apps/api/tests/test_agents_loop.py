"""B2.2b: an agent that chooses its own read tools inside hard limits."""

import json
import json as jsonlib

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from resolveflow_api.agents.contracts import AgentRole
from resolveflow_api.agents.llm import InvalidModelOutput, StructuredLLM
from resolveflow_api.agents.llm.scripted import ScriptedModel
from resolveflow_api.agents.loop import AgentStepLimit, run_agent
from resolveflow_api.agents.roles import (
    COMMON_RULES,
    FINANCE,
    ORDER_INVESTIGATOR,
    POLICY_CHECKER,
    RoleSpec,
)
from resolveflow_api.policies.evaluator import Remedy
from resolveflow_api.seed import ScenarioIds
from tests.agent_helpers import call, finish
from tests.test_agents_case_reads import open_case, sessions

INVESTIGATOR = "Your role is ORDER_INVESTIGATOR"
FINANCE_MARKER = "Your role is FINANCE"


def model(marker: str, *responses: str) -> tuple[StructuredLLM, ScriptedModel]:
    scripted = ScriptedModel({marker: responses})
    return StructuredLLM(scripted, retry_delay_seconds=0), scripted


async def test_agent_chooses_its_tools_then_finishes(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    case_id = await open_case(db_engine, damaged, "damaged", 1)
    llm, scripted = model(
        INVESTIGATOR,
        call("orders.read"),
        call("delivery.read"),
        finish("Delivered with carrier damage.", remedy="replacement"),
    )
    async with sessions(db_engine)() as session:
        run = await run_agent(session, case_id, ORDER_INVESTIGATOR, llm)

    assert run.finding.role == AgentRole.ORDER_INVESTIGATOR
    assert run.finding.case_id == case_id
    assert run.finding.draft.recommended_remedy == Remedy.REPLACEMENT
    assert run.trace.steps == 3
    assert [(c.tool, c.outcome) for c in run.trace.tool_calls] == [
        ("orders.read", "ok"),
        ("delivery.read", "ok"),
    ]
    # The first turn has no data; later turns carry what the agent chose to read.
    first, _, third = (json.loads(r.input_text) for r in scripted.requests)
    assert first["observations"] == [] and first["steps_left"] == 4
    assert third["steps_left"] == 2
    assert [o["tool"] for o in third["observations"]] == ["orders.read", "delivery.read"]
    assert damaged.order_number in scripted.requests[2].input_text


async def test_the_agent_can_read_less_than_everything(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    case_id = await open_case(db_engine, scenarios["damaged_item"], "damaged", 1)
    llm, scripted = model(INVESTIGATOR, call("delivery.read"), finish("Carrier logged damage."))
    async with sessions(db_engine)() as session:
        run = await run_agent(session, case_id, ORDER_INVESTIGATOR, llm)
    assert [c.tool for c in run.trace.tool_calls] == ["delivery.read"]
    assert "order_number" not in scripted.requests[1].input_text


async def test_a_tool_outside_the_role_is_refused_and_not_run(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    case_id = await open_case(db_engine, damaged, "damaged", 1)
    llm, scripted = model(
        FINANCE_MARKER, call("orders.read"), call("finance.payment.read"), finish("Refundable.")
    )
    async with sessions(db_engine)() as session:
        run = await run_agent(session, case_id, FINANCE, llm)

    assert [(c.tool, c.outcome) for c in run.trace.tool_calls] == [
        ("orders.read", "not_permitted"),
        ("finance.payment.read", "ok"),
    ]
    assert damaged.order_number not in "".join(r.input_text for r in scripted.requests)
    assert "not permitted" in scripted.requests[1].input_text


async def test_an_agent_cannot_finish_before_reading(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    case_id = await open_case(db_engine, scenarios["damaged_item"], "damaged", 1)
    llm, _ = model(
        INVESTIGATOR, finish("Guessing."), call("orders.read"), finish("Read it, all fine.")
    )
    async with sessions(db_engine)() as session:
        run = await run_agent(session, case_id, ORDER_INVESTIGATOR, llm)
    assert [c.outcome for c in run.trace.tool_calls] == ["finished_too_early", "ok"]
    assert run.finding.draft.summary == "Read it, all fine."


async def test_a_repeated_read_is_not_run_twice_and_the_budget_ends_the_loop(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    case_id = await open_case(db_engine, scenarios["damaged_item"], "damaged", 1)
    llm, scripted = model(INVESTIGATOR, *[call("orders.read")] * 6)
    async with sessions(db_engine)() as session:
        with pytest.raises(AgentStepLimit):
            await run_agent(session, case_id, ORDER_INVESTIGATOR, llm, max_steps=4)
    assert len(scripted.requests) == 4  # the budget stops the loop; no fifth call


@pytest.mark.parametrize(
    "bad",
    [
        jsonlib.dumps({"action": "call_tool", "tool": None, "draft": None}),
        jsonlib.dumps({"action": "call_tool", "tool": "finance.refund.create", "draft": None}),
        jsonlib.dumps({"action": "run_sql", "tool": "orders.read", "draft": None}),
        jsonlib.dumps({"action": "call_tool", "tool": "orders.read", "draft": None, "x": 1}),
    ],
)
async def test_malformed_or_invented_steps_are_rejected(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds], bad: str
) -> None:
    case_id = await open_case(db_engine, scenarios["damaged_item"], "damaged", 1)
    llm, scripted = model(INVESTIGATOR, bad, call("orders.read"))
    async with sessions(db_engine)() as session:
        with pytest.raises(InvalidModelOutput):
            await run_agent(session, case_id, ORDER_INVESTIGATOR, llm)
    assert len(scripted.requests) == 1


async def test_a_role_without_tools_may_finish_at_once(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    case_id = await open_case(db_engine, scenarios["damaged_item"], "damaged", 1)
    intake = RoleSpec(AgentRole.INTAKE, COMMON_RULES + "Your role is INTAKE.\n")
    llm, _ = model("Your role is INTAKE", finish("Nothing to read."))
    async with sessions(db_engine)() as session:
        run = await run_agent(session, case_id, intake, llm)
    assert run.trace.tool_calls == () and run.trace.steps == 1


async def test_policy_checker_finding_records_the_evidence_it_read(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    case_id = await open_case(db_engine, scenarios["damaged_item"], "damaged", 1)
    llm, scripted = model(
        "Your role is POLICY_CHECKER", call("policy.decision.read"), finish("Eligible.")
    )
    async with sessions(db_engine)() as session:
        run = await run_agent(session, case_id, POLICY_CHECKER, llm)
    seen = json.loads(scripted.requests[1].input_text)["observations"][0]["result"]
    assert [str(i) for i in run.finding.evidence_ids] == [seen["evidence_id"]]


def test_bad_step_budget_is_rejected() -> None:
    with pytest.raises(ValueError):
        import asyncio

        asyncio.run(run_agent(None, None, ORDER_INVESTIGATOR, None, max_steps=0))  # type: ignore[arg-type]


async def test_reading_the_same_tool_twice_is_refused_the_second_time(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    case_id = await open_case(db_engine, scenarios["damaged_item"], "damaged", 1)
    llm, _ = model(INVESTIGATOR, call("orders.read"), call("orders.read"), finish("Done."))
    async with sessions(db_engine)() as session:
        run = await run_agent(session, case_id, ORDER_INVESTIGATOR, llm)
    assert [c.outcome for c in run.trace.tool_calls] == ["ok", "already_read"]


async def test_every_turn_carries_a_brief_without_customer_words_or_identity(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    case_id = await open_case(db_engine, damaged, "damaged", 1)
    llm, scripted = model(FINANCE_MARKER, call("finance.payment.read"), finish("ok"))
    async with sessions(db_engine)() as session:
        await run_agent(session, case_id, FINANCE, llm)

    for request in scripted.requests:
        brief = json.loads(request.input_text)["case_brief"]
        assert brief == {
            "issue": {
                "issue_type": "damaged",
                "scope": "order_line",
                "sku": "SKU-SPEAKER",
                "claimed_quantity": 1,
            }
        }
        assert "customer" not in request.input_text.lower().replace("customer-complaint", "")
