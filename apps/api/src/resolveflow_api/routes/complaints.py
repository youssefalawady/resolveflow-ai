"""Demo text complaint endpoints."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resolveflow_api.config import get_settings
from resolveflow_api.db import engine
from resolveflow_api.domain.case_state import CaseConflict
from resolveflow_api.domain.complaint_contracts import ComplaintView, ContinueComplaint, Intake
from resolveflow_api.domain.complaint_store import ComplaintInputError, ComplaintNotFound
from resolveflow_api.domain.complaints import ComplaintWorkflow

router = APIRouter(prefix="/complaints", tags=["complaints"])
sessions = async_sessionmaker(engine, expire_on_commit=False)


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
    customer_ref: CustomerRef,
    session: Session,
    now: Clock,
) -> ComplaintView:
    try:
        async with session.begin():
            result = await ComplaintWorkflow(session, now).submit(customer_ref, intake)
    except (ComplaintNotFound, ComplaintInputError, CaseConflict) as error:
        raise complaint_error(error) from error
    if result.duplicate:
        response.status_code = 200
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
            return await workflow.continue_case(case_id, customer_ref, command)
    except (ComplaintNotFound, CaseConflict) as error:
        raise complaint_error(error) from error
