"""Development voice rendezvous. Existing complaint and staff records own case state."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from resolveflow_api.domain.case_state import CaseState
from resolveflow_api.domain.complaint_store import ComplaintNotFound
from resolveflow_api.domain.complaints import ComplaintWorkflow
from resolveflow_api.domain.staff import staff_status
from resolveflow_api.routes.complaints import Clock, CustomerRef, Session
from resolveflow_api.routes.staff import Staff

router = APIRouter(tags=["voice"])


class Handoff(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: UUID
    turn_id: UUID
    case_id: UUID | None = None
    language: Literal["ar", "en"]
    failures: int = Field(ge=0, le=2)
    reason: Literal["requested", "recognition_failed_twice", "engine"]
    confirmed_order: str | None = Field(default=None, max_length=40)
    issue: str | None = Field(default=None, max_length=40)


class Ticket(Handoff):
    created: datetime
    customer: str
    workflow: str
    holder: str | None = None


# Only for a single-process demo. No audio, free text or permanent customer record.
tickets: dict[UUID, Ticket] = {}


def expire() -> None:
    cutoff = datetime.now(UTC) - timedelta(minutes=30)
    for key in [k for k, v in tickets.items() if v.created < cutoff]:
        del tickets[key]


@router.post("/voice/handoffs")
async def request(
    body: Handoff, customer: CustomerRef, session: Session, now: Clock
) -> dict[str, str]:
    state = "NO_CASE"
    if body.case_id:
        try:
            view = await ComplaintWorkflow(session, now).get(body.case_id, customer)
        except ComplaintNotFound as exc:
            raise HTTPException(404) from exc
        state = view.state.value
        if state != CaseState.ESCALATED:
            raise HTTPException(409, "Escalate the case first")
    expire()
    if body.session_id not in tickets and len(tickets) >= 200:
        raise HTTPException(503)
    ticket = tickets.setdefault(
        body.session_id,
        Ticket(**body.model_dump(), customer=customer, created=datetime.now(UTC), workflow=state),
    )
    if ticket.customer != customer or ticket.case_id != body.case_id:
        raise HTTPException(409)
    return {"status": "waiting"}


@router.get("/voice/handoffs/{key}")
async def ownership(
    key: UUID, customer: CustomerRef, session: Session, now: Clock
) -> dict[str, str]:
    expire()
    ticket = tickets.get(key)
    if not ticket or ticket.customer != customer:
        raise HTTPException(404)
    if ticket.case_id:
        status = await staff_status(session, ticket.case_id)
        if status.closed:
            return {"status": "closed"}
        holder = status.active_holder(now)
    else:
        holder = ticket.holder
    return {"status": "human" if holder else "waiting"}


@router.get("/staff/voice")
async def queue(_: Staff, session: Session) -> list[Ticket]:
    expire()
    return list(tickets.values())


@router.post("/staff/voice/{key}/claim")
async def claim(key: UUID, staff: Staff, session: Session) -> dict[str, str]:
    expire()
    ticket = tickets.get(key)
    if not ticket:
        raise HTTPException(404)
    if ticket.case_id:
        raise HTTPException(409, "Use the staff case claim endpoint")
    # No await between the ownership check and assignment in this single event loop.
    if ticket.holder and ticket.holder != staff:
        raise HTTPException(409)
    ticket.holder = staff
    return {"status": "human"}
