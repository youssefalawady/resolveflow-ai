import asyncio
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from resolveflow_api.domain.case_state import CaseConflict, CaseState, next_version
from resolveflow_api.domain.complaint_contracts import Advance, Agree, Intake
from resolveflow_api.domain.complaints import ComplaintWorkflow
from resolveflow_api.domain.fingerprint import issue_fingerprint
from resolveflow_api.failures import FailureInjector, FailureMode
from resolveflow_api.models import Customer, Refund, Shipment, StockReservation
from resolveflow_api.seed import SCENARIO_NOW, ScenarioIds


def test_fingerprint_normalizes_incident_and_distinguishes_issues() -> None:
    args = {"order_id": UUID(int=1), "order_line_id": UUID(int=2), "quantity": 1}
    first = issue_fingerprint(**args, issue_type="damaged", incident_reference="Parcel １２")
    assert first == issue_fingerprint(
        **args, issue_type="damaged", incident_reference=" parcel ١٢ "
    )
    assert first != issue_fingerprint(
        **args, issue_type="missing_item", incident_reference="parcel 12"
    )
    assert first != issue_fingerprint(**args, issue_type="damaged", incident_reference="parcel 13")


@pytest.mark.parametrize(
    "state",
    [
        state
        for state in CaseState
        if state.value
        not in {
            "RESOLVED",
            "ESCALATED",
        }
    ],
)
def test_escalation_and_stale_versions(state: CaseState) -> None:
    assert next_version(state, CaseState.ESCALATED, actual_version=1, expected_version=1) == 2
    with pytest.raises(CaseConflict):
        next_version(state, CaseState.ESCALATED, actual_version=2, expected_version=1)


def test_case_cannot_skip_to_execution_or_leave_terminal() -> None:
    with pytest.raises(CaseConflict):
        next_version(CaseState.INTAKE, CaseState.EXECUTE, actual_version=1, expected_version=1)
    with pytest.raises(CaseConflict):
        next_version(CaseState.RESOLVED, CaseState.ESCALATED, actual_version=1, expected_version=1)


@pytest.mark.parametrize(
    ("remedy", "mode"),
    [
        ("refund", None),
        ("replacement", None),
        ("replacement", FailureMode.KNOWN_FAILURE),
        ("refund", FailureMode.UNCERTAIN_OUTCOME),
    ],
)
async def test_concurrent_intake_and_resume(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
    remedy: str,
    mode: FailureMode | None,
) -> None:
    scenario = scenarios["damaged_item"]
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)
    async with sessions() as session:
        customer_ref = await session.scalar(
            select(Customer.external_ref).where(Customer.id == scenario.customer_id)
        )
    assert customer_ref is not None
    intake = Intake(
        order_number=scenario.order_number.lower(),
        order_confirmed=True,
        issue_type="damaged",
        line_number=1,
        quantity=1,
        text="السماعة damaged",
        language="ar",
    )

    async def submit() -> None:
        async with sessions.begin() as session:
            workflow = ComplaintWorkflow(session, SCENARIO_NOW)
            replies.append(await workflow.submit(customer_ref, intake))

    replies = []
    await asyncio.gather(submit(), submit())
    first, duplicate = sorted(replies, key=lambda reply: reply.duplicate)
    assert not first.duplicate and duplicate.duplicate
    assert first.case_id == duplicate.case_id
    assert first.state == CaseState.AWAITING_AGREEMENT
    proposal = next(proposal for proposal in first.proposals if proposal.remedy == remedy)
    async with sessions.begin() as session:
        distinct = await ComplaintWorkflow(session, SCENARIO_NOW).submit(
            customer_ref, intake.model_copy(update={"issue_type": "wrong_item"})
        )
        assert distinct.case_id != first.case_id
    async with sessions.begin() as session:
        agreed = await ComplaintWorkflow(session, SCENARIO_NOW).continue_case(
            first.case_id,
            customer_ref,
            Agree(
                kind="agree",
                proposal_id=proposal.proposal_id,
                expected_version=first.state_version,
            ),
        )
    assert agreed.state == CaseState.EXECUTE
    failure_action = "refund" if remedy == "refund" else "create_shipment"
    failures = FailureInjector("test", {failure_action: [mode]} if mode else None)
    advance = Advance(kind="advance", expected_version=agreed.state_version)
    async with sessions.begin() as session:
        workflow = ComplaintWorkflow(session, SCENARIO_NOW, failures=failures)
        result = await workflow.continue_case(first.case_id, customer_ref, advance)
    if mode == FailureMode.UNCERTAIN_OUTCOME:
        assert result.state == CaseState.EXECUTE
        async with sessions.begin() as session:
            workflow = ComplaintWorkflow(session, SCENARIO_NOW)
            result = await workflow.continue_case(first.case_id, customer_ref, advance)

    async with sessions.begin() as session:
        workflow = ComplaintWorkflow(session, SCENARIO_NOW)
        with pytest.raises(CaseConflict):
            await workflow.continue_case(first.case_id, customer_ref, advance)
        entity = Refund if remedy == "refund" else Shipment
        count = await session.scalar(select(func.count()).select_from(entity))
        if mode == FailureMode.KNOWN_FAILURE:
            assert result.state == CaseState.ESCALATED
            assert result.escalation_reason == "REPLACEMENT_ABORTED_STOCK_RELEASED"
            assert count == 0
            reservation_status = await session.scalar(
                select(StockReservation.status).where(StockReservation.case_id == first.case_id)
            )
            assert reservation_status == "RELEASED"
        else:
            assert result.state == CaseState.RESOLVED
            assert count == 1
