"""Demo text complaint endpoints."""

import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resolveflow_api.agents import events
from resolveflow_api.agents.contracts import AgentRole, Finding
from resolveflow_api.agents.intake import IntakeProposal, propose_intake
from resolveflow_api.agents.llm import ModelError
from resolveflow_api.agents.loop import AgentTrace
from resolveflow_api.config import get_settings
from resolveflow_api.db import engine
from resolveflow_api.domain.case_state import TERMINAL_STATES, CaseConflict, CaseState
from resolveflow_api.domain.complaint_contracts import (
    ComplaintView,
    ContinueComplaint,
    Intake,
    RequestHuman,
)
from resolveflow_api.domain.complaint_store import ComplaintInputError, ComplaintNotFound
from resolveflow_api.domain.complaints import ComplaintWorkflow
from resolveflow_api.workflow.agent_graph import AgentOutcome, AgentWorkflow
from resolveflow_api.workflow.runtime import build_agent_workflow

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/complaints", tags=["complaints"])
sessions = async_sessionmaker(engine, expire_on_commit=False)
REVIEW_REQUIRED = "case.agent_review_required"


@lru_cache
def _configured_agents() -> AgentWorkflow | None:
    return build_agent_workflow(get_settings(), sessions)


def agent_workflow() -> AgentWorkflow | None:
    """The agent workflow when AGENTS_PROVIDER is on, otherwise None."""
    return _configured_agents()


Agents = Annotated[AgentWorkflow | None, Depends(agent_workflow)]


class IntakeText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class AgentReview(BaseModel):
    """Internal agent findings for one case. Development only until staff access exists."""

    enabled: bool
    complete: bool
    case_state: str | None = None
    rounds: list[list[AgentRole]] = []
    findings: list[Finding] = []
    traces: list[AgentTrace] = []
    failures: dict[AgentRole, str] = {}
    escalation_reason: str | None = None
    handoff_fallback: str | None = None

    @classmethod
    def of(cls, outcome: AgentOutcome) -> "AgentReview":
        return cls(
            enabled=True,
            complete=outcome.complete,
            case_state=outcome.case_state.value,
            rounds=[list(roles) for roles in outcome.rounds],
            findings=list(outcome.findings),
            traces=list(outcome.traces),
            failures=outcome.failures,
            escalation_reason=outcome.escalation_reason,
            handoff_fallback=outcome.handoff_fallback,
        )


async def review_in_background(workflow: AgentWorkflow, case_id: UUID) -> None:
    """Run after the response is sent. A failure leaves the case as A3 decided it."""
    try:
        await workflow.review(case_id)
    except Exception as error:  # noqa: BLE001 - the customer response was already sent
        logger.error("Agent review failed for case %s: %s", case_id, type(error).__name__)


async def complaint_session() -> AsyncIterator[AsyncSession]:
    if get_settings().app_env not in {"development", "test"}:
        raise HTTPException(status_code=404, detail="Not found.")
    async with sessions() as session:
        yield session


def complaint_clock() -> datetime:
    return datetime.now(UTC)


Session = Annotated[AsyncSession, Depends(complaint_session)]
Clock = Annotated[datetime, Depends(complaint_clock)]
CustomerRef = Annotated[str, Header(alias="X-Demo-Customer-Ref", min_length=1, max_length=40)]


def complaint_error(error: ComplaintNotFound | ComplaintInputError | CaseConflict) -> HTTPException:
    if isinstance(error, ComplaintNotFound):
        return HTTPException(status_code=404, detail=str(error))
    if isinstance(error, ComplaintInputError):
        return HTTPException(status_code=422, detail=str(error))
    return HTTPException(status_code=409, detail=str(error))


@router.post("", status_code=201)
async def submit_complaint(
    intake: Intake,
    response: Response,
    background: BackgroundTasks,
    customer_ref: CustomerRef,
    session: Session,
    now: Clock,
    agents: Agents,
) -> ComplaintView:
    try:
        async with session.begin():
            workflow = ComplaintWorkflow(session, now)
            result = await workflow.submit(customer_ref, intake)
            if agents is not None and not result.duplicate and result.state not in TERMINAL_STATES:
                case = await workflow.store.get_case(result.case_id, customer_ref, lock=True)
                await workflow.store.append(case, REVIEW_REQUIRED, {})
    except (ComplaintNotFound, ComplaintInputError, CaseConflict) as error:
        raise complaint_error(error) from error
    if result.duplicate:
        response.status_code = 200
    elif agents is not None:
        background.add_task(review_in_background, agents, result.case_id)
    return result


@router.get("/{case_id}")
async def get_complaint(
    case_id: UUID,
    customer_ref: CustomerRef,
    session: Session,
    now: Clock,
) -> ComplaintView:
    try:
        async with session.begin():
            return await ComplaintWorkflow(session, now).get(case_id, customer_ref)
    except ComplaintNotFound as error:
        raise complaint_error(error) from error


@router.post("/{case_id}/continue")
async def continue_complaint(
    case_id: UUID,
    command: Annotated[ContinueComplaint, Body(discriminator="kind")],
    customer_ref: CustomerRef,
    session: Session,
    now: Clock,
) -> ComplaintView:
    try:
        async with session.begin():
            workflow = ComplaintWorkflow(session, now)
            if not isinstance(command, RequestHuman):
                # Serialize this check with the review's reconciliation and the remedy.
                case = await workflow.store.get_case(case_id, customer_ref, lock=True)
                if (
                    CaseState(case.state) not in TERMINAL_STATES
                    and await workflow.store.latest(case, REVIEW_REQUIRED) is not None
                    and await workflow.store.latest(case, events.RECONCILED) is None
                ):
                    raise CaseConflict("Agent review is pending. Retry after review completes.")
            return await workflow.continue_case(case_id, customer_ref, command)
    except (ComplaintNotFound, CaseConflict) as error:
        raise complaint_error(error) from error


@router.get("/{case_id}/agents")
async def get_agent_review(
    case_id: UUID,
    customer_ref: CustomerRef,
    session: Session,
    now: Clock,
    agents: Agents,
) -> AgentReview:
    """What the agents found. Internal data: this route only exists in development and test."""
    try:
        async with session.begin():
            await ComplaintWorkflow(session, now).get(case_id, customer_ref)  # ownership check
    except ComplaintNotFound as error:
        raise complaint_error(error) from error
    if agents is None:
        return AgentReview(enabled=False, complete=False)
    return AgentReview.of(await agents.outcome(case_id))


@router.post("/{case_id}/agents/review")
async def run_agent_review(
    case_id: UUID,
    customer_ref: CustomerRef,
    session: Session,
    now: Clock,
    agents: Agents,
) -> AgentReview:
    """Run, or resume, the agent review now and wait for it. Safe to call again."""
    if agents is None:
        raise HTTPException(status_code=503, detail="Agents are switched off.")
    try:
        async with session.begin():
            await ComplaintWorkflow(session, now).get(case_id, customer_ref)  # ownership check
    except ComplaintNotFound as error:
        raise complaint_error(error) from error
    return AgentReview.of(await agents.review(case_id))


@router.post("/intake")
async def propose_complaint(
    body: IntakeText,
    customer_ref: CustomerRef,
    session: Session,
    agents: Agents,
) -> IntakeProposal:
    """Turn the customer's own words into proposed fields. It opens no case and changes nothing.

    The customer confirms the read-back, then the client submits the fields to POST /complaints.
    """
    if agents is None:
        raise HTTPException(status_code=503, detail="Agents are switched off.")
    try:
        return await propose_intake(session, customer_ref, body.text, agents.llm)
    except ModelError as error:
        raise HTTPException(status_code=502, detail="The assistant could not read this.") from error
