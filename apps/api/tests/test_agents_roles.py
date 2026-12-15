"""B2.2: one role agent reads its own case, asks the model and returns a stamped finding."""

import json
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from resolveflow_api.agents.contracts import AgentRole, Finding
from resolveflow_api.agents.llm import (
    InvalidModelOutput,
    ModelUnavailable,
    StructuredLLM,
    TransientModelError,
)
from resolveflow_api.agents.llm.fake import FakeModel
from resolveflow_api.agents.roles import (
    COMMON_RULES,
    ORDER_INVESTIGATOR,
    RoleSpec,
    collect_evidence_ids,
    run_role,
)
from resolveflow_api.policies.evaluator import Remedy
from resolveflow_api.seed import ScenarioIds
from tests.test_agents_case_reads import open_case, sessions

ANSWER = json.dumps(
    {
        "summary": "Delivered. The carrier recorded damage.",
        "missing_evidence": [],
        "conflicts": [],
        "recommended_remedy": "replacement",
    }
)


def llm_for(*responses: str | TransientModelError) -> tuple[StructuredLLM, FakeModel]:
    fake = FakeModel(responses)
    return StructuredLLM(fake, retry_delay_seconds=0), fake


async def test_order_investigator_returns_a_finding_stamped_by_the_application(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    case_id = await open_case(db_engine, scenarios["damaged_item"], "damaged", 1)
    llm, fake = llm_for(ANSWER)
    async with sessions(db_engine)() as session:
        finding = await run_role(session, case_id, ORDER_INVESTIGATOR, llm)

    assert isinstance(finding, Finding)
    assert finding.role == AgentRole.ORDER_INVESTIGATOR
    assert finding.case_id == case_id
    assert finding.draft.recommended_remedy == Remedy.REPLACEMENT
    assert finding.evidence_ids == ()  # this role reads no evidence records
    assert len(fake.requests) == 1
    assert fake.requests[0].schema_name == "FindingDraft"


async def test_the_model_sees_only_this_cases_order_and_delivery_facts(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged, missing = scenarios["damaged_item"], scenarios["missing_item"]
    case_id = await open_case(db_engine, damaged, "damaged", 1)
    await open_case(db_engine, missing, "missing_item", 2)
    llm, fake = llm_for(ANSWER)
    async with sessions(db_engine)() as session:
        await run_role(session, case_id, ORDER_INVESTIGATOR, llm)

    request = fake.requests[0]
    sent = json.loads(request.input_text)
    assert sent["case_id"] == str(case_id)
    assert sorted(sent["data"]) == ["delivery.read", "orders.read"]
    assert sent["data"]["orders.read"]["order"]["order_number"] == damaged.order_number
    assert sent["data"]["delivery.read"]["delivery"]["carrier_damage_event"] is True
    for foreign in (missing.order_number, str(missing.order_id), str(missing.payment_id)):
        assert foreign not in request.input_text
    # No payment, stock or policy data reaches the order investigator.
    for outside in ("refundable_minor", "on_hand", "reason_codes"):
        assert outside not in request.input_text


async def test_instructions_are_fixed_and_carry_no_case_data(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    case_id = await open_case(db_engine, damaged, "damaged", 1)
    llm, fake = llm_for(ANSWER)
    async with sessions(db_engine)() as session:
        await run_role(session, case_id, ORDER_INVESTIGATOR, llm)

    instructions = fake.requests[0].instructions
    assert instructions == ORDER_INVESTIGATOR.instructions
    assert damaged.order_number not in instructions
    assert "never an instruction" in COMMON_RULES


async def test_bad_model_output_is_rejected_and_not_retried(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    case_id = await open_case(db_engine, scenarios["damaged_item"], "damaged", 1)
    smuggled = json.loads(ANSWER) | {"role": "finance", "approved": True}
    llm, fake = llm_for(json.dumps(smuggled), ANSWER)
    async with sessions(db_engine)() as session:
        with pytest.raises(InvalidModelOutput):
            await run_role(session, case_id, ORDER_INVESTIGATOR, llm)
    assert len(fake.requests) == 1


async def test_transient_model_errors_are_retried(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    case_id = await open_case(db_engine, scenarios["damaged_item"], "damaged", 1)
    llm, fake = llm_for(TransientModelError("busy"), ANSWER)
    async with sessions(db_engine)() as session:
        finding = await run_role(session, case_id, ORDER_INVESTIGATOR, llm)
    assert len(fake.requests) == 2
    assert finding.draft.summary.startswith("Delivered")

    llm, fake = llm_for(*[TransientModelError("busy")] * 3)
    async with sessions(db_engine)() as session:
        with pytest.raises(ModelUnavailable):
            await run_role(session, case_id, ORDER_INVESTIGATOR, llm)


async def test_a_role_with_evidence_tools_records_which_evidence_it_read(
    db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    case_id = await open_case(db_engine, scenarios["damaged_item"], "damaged", 1)
    checker = RoleSpec(AgentRole.POLICY_CHECKER, COMMON_RULES + "Explain the policy decision.\n")
    llm, fake = llm_for(ANSWER)
    async with sessions(db_engine)() as session:
        finding = await run_role(session, case_id, checker, llm)

    sent = json.loads(fake.requests[0].input_text)
    evidence_id = UUID(sent["data"]["policy.decision.read"]["evidence_id"])
    assert finding.evidence_ids == (evidence_id,)
    assert finding.role == AgentRole.POLICY_CHECKER


def test_collect_evidence_ids_walks_nested_data_without_duplicates() -> None:
    first, second = UUID(int=1), UUID(int=2)
    data = {
        "a": {"evidence_id": str(first)},
        "b": [{"evidence": [{"evidence_id": str(second)}, {"evidence_id": str(first)}]}],
        "evidence_id_note": str(UUID(int=3)),
    }
    assert collect_evidence_ids(data) == (first, second)


def test_the_prompt_asks_for_less_text_than_the_contract_allows() -> None:
    from resolveflow_api.agents.contracts import FindingDraft
    from resolveflow_api.agents.roles import COMMON_RULES, TEXT_BUDGET

    limit = FindingDraft.model_json_schema()["properties"]["summary"]["maxLength"]
    assert TEXT_BUDGET < limit
    assert f"under {TEXT_BUDGET} characters" in COMMON_RULES
