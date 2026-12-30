"""Messages between the customer and the staff member who took over an escalated case.

Messages are ``case_events`` rows, like every other staff action, so they share the audit trail.
They are words only: nothing said here changes the case state, money or stock.
"""

from collections.abc import Iterable
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.domain.case_state import CaseConflict, CaseState
from resolveflow_api.domain.complaint_store import ComplaintStore
from resolveflow_api.domain.staff import CLOSED, MESSAGE, staff_status
from resolveflow_api.models import CaseEvent

CUSTOMER_MESSAGE = "customer.message"


class DeskMessage(BaseModel):
    sequence: int
    sender: Literal["customer", "staff"]
    text: str
    at: datetime


def messages_of(events: Iterable[CaseEvent]) -> list[DeskMessage]:
    """The conversation, oldest first. A staff note is internal and never part of it."""
    found = []
    for event in events:
        key = "customer_message" if event.event_type == CLOSED else "text"
        if event.event_type not in {MESSAGE, CUSTOMER_MESSAGE, CLOSED} or not event.payload.get(
            key
        ):
            continue
        found.append(
            DeskMessage(
                sequence=event.sequence,
                sender="customer" if event.event_type == CUSTOMER_MESSAGE else "staff",
                text=str(event.payload[key]),
                at=event.occurred_at,
            )
        )
    return found


async def desk_messages(session: AsyncSession, case_id: UUID) -> list[DeskMessage]:
    events = await session.scalars(
        select(CaseEvent)
        .where(
            CaseEvent.case_id == case_id,
            CaseEvent.event_type.in_([MESSAGE, CUSTOMER_MESSAGE, CLOSED]),
        )
        .order_by(CaseEvent.sequence)
    )
    return messages_of(events)


async def customer_says(store: ComplaintStore, case_id: UUID, customer_ref: str, text: str) -> None:
    """Add the customer's words to a case that a person is handling, or will handle."""
    case = await store.get_case(case_id, customer_ref, lock=True)
    if case.state != CaseState.ESCALATED:
        raise CaseConflict("This complaint is not with our team.")
    if (await staff_status(store.session, case_id)).closed:
        raise CaseConflict("This complaint is already closed.")
    await store.append(case, CUSTOMER_MESSAGE, {"text": text}, customer=True)
