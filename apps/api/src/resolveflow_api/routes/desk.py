"""The customer's side of a complaint that a person took over: its status and the messages.

The customer is the demo customer header, or on a call the signed caller token. Development and
test only, like the complaint routes. Staff notes, reasons and agent findings are never returned.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.agents import caller
from resolveflow_api.domain.case_state import CaseConflict
from resolveflow_api.domain.complaint_store import ComplaintNotFound
from resolveflow_api.domain.complaints import ComplaintWorkflow
from resolveflow_api.domain.desk_chat import DeskMessage, customer_says, desk_messages
from resolveflow_api.domain.staff import staff_status
from resolveflow_api.models import Case, CaseIssue, Customer, Order
from resolveflow_api.routes.calls import call_key
from resolveflow_api.routes.complaints import Clock, complaint_error, complaint_session

router = APIRouter(prefix="/desk", tags=["desk"])
Session = Annotated[AsyncSession, Depends(complaint_session)]


def desk_customer(
    customer_ref: Annotated[
        str | None, Header(alias="X-Demo-Customer-Ref", min_length=1, max_length=40)
    ] = None,
    token: Annotated[str | None, Header(alias="X-Caller-Token", max_length=120)] = None,
) -> str:
    """A caller token wins over the page's profile: a call runs as whoever it identified."""
    if token is not None:
        verified = caller.verify(token, call_key())
        if verified is None:
            raise HTTPException(status_code=403, detail="This call has not identified a customer.")
        return verified
    if customer_ref is None:
        raise HTTPException(status_code=422, detail="A customer is required.")
    return customer_ref


DeskCustomer = Annotated[str, Depends(desk_customer)]


class DeskStatus(BaseModel):
    case_id: UUID
    state: str
    with_staff: bool
    closed: bool
    messages: list[DeskMessage]


class MyComplaint(DeskStatus):
    order_number: str | None
    issue_type: str


class Say(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


async def status_of(session: AsyncSession, case_id: UUID, state: str, now: Clock) -> DeskStatus:
    staff = await staff_status(session, case_id)
    return DeskStatus(
        case_id=case_id,
        state=state,
        with_staff=staff.active_holder(now) is not None,
        closed=staff.closed,
        messages=await desk_messages(session, case_id),
    )


@router.get("/cases")
async def my_complaints(
    customer_ref: DeskCustomer, session: Session, now: Clock
) -> list[MyComplaint]:
    """This customer's complaints, newest first, so the store can show how each one ended."""
    async with session.begin():
        rows = (
            await session.execute(
                select(Case.id, Case.state, Order.order_number, CaseIssue.issue_type)
                .join(Customer, Case.customer_id == Customer.id)
                .join(CaseIssue, CaseIssue.case_id == Case.id)
                .outerjoin(Order, Case.order_id == Order.id)
                .where(Customer.external_ref == customer_ref)
                .order_by(Case.created_at.desc())
                .limit(20)
            )
        ).all()
        return [
            MyComplaint(
                **(await status_of(session, case_id, state, now)).model_dump(),
                order_number=order_number,
                issue_type=issue_type,
            )
            for case_id, state, order_number, issue_type in rows
        ]


@router.get("/cases/{case_id}")
async def desk_status(
    case_id: UUID, customer_ref: DeskCustomer, session: Session, now: Clock
) -> DeskStatus:
    try:
        async with session.begin():
            case = await ComplaintWorkflow(session, now).store.get_case(case_id, customer_ref)
            return await status_of(session, case_id, case.state, now)
    except ComplaintNotFound as error:
        raise complaint_error(error) from error


@router.post("/cases/{case_id}/messages", status_code=201)
async def say_to_staff(
    case_id: UUID, body: Say, customer_ref: DeskCustomer, session: Session, now: Clock
) -> DeskStatus:
    try:
        async with session.begin():
            store = ComplaintWorkflow(session, now).store
            await customer_says(store, case_id, customer_ref, body.text)
            case = await store.get_case(case_id, customer_ref)
            return await status_of(session, case_id, case.state, now)
    except (ComplaintNotFound, CaseConflict) as error:
        raise complaint_error(error) from error
