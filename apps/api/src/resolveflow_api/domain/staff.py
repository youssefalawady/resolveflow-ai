"""Staff work on escalated cases: claim with a lease, release, close.

A staff action is a ``case_events`` row with ``actor_type="staff"``, so the audit trail and the
claim state live in one place and the schema does not change. The claim is decided under a
``FOR UPDATE`` lock on the case row, so two staff members racing for one case cannot both win.
Replaying the staff events in order gives the current status; an expired lease counts as free.

Staff cannot move money or stock here. Escalated is a final state for the automatic workflow, so
closing records the human outcome and takes the case off the queue without changing its state.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.domain.case_state import CaseConflict, CaseState
from resolveflow_api.models import Case, CaseEvent

CLAIMED = "staff.claimed"
RELEASED = "staff.released"
CLOSED = "staff.closed"
MESSAGE = "staff.message"
STAFF_EVENTS = (CLAIMED, RELEASED, CLOSED)
Resolution = Literal["resolved_by_staff", "customer_contacted", "no_action_needed"]
DEFAULT_LEASE_SECONDS = 900


class StaffNotFound(LookupError):
    """No such case."""


@dataclass(frozen=True)
class StaffStatus:
    holder: str | None = None
    lease_expires_at: datetime | None = None
    closed_by: str | None = None
    resolution: str | None = None

    @property
    def closed(self) -> bool:
        return self.closed_by is not None

    def active_holder(self, now: datetime) -> str | None:
        if self.holder and self.lease_expires_at and self.lease_expires_at > now:
            return self.holder
        return None


def replay(events: list[tuple[str, str, dict[str, Any]]]) -> StaffStatus:
    """Fold ``(event_type, actor_id, payload)`` rows, oldest first, into the current status."""
    holder: str | None = None
    expires: datetime | None = None
    closed_by: str | None = None
    resolution: str | None = None
    for event_type, actor_id, payload in events:
        if event_type == CLAIMED:
            holder, expires = actor_id, datetime.fromisoformat(payload["lease_expires_at"])
        elif event_type == RELEASED:
            holder, expires = None, None
        elif event_type == CLOSED:
            holder, expires = None, None
            closed_by, resolution = actor_id, payload["resolution"]
    return StaffStatus(holder, expires, closed_by, resolution)


async def staff_status(session: AsyncSession, case_id: UUID) -> StaffStatus:
    rows = await session.execute(
        select(CaseEvent.event_type, CaseEvent.actor_id, CaseEvent.payload)
        .where(CaseEvent.case_id == case_id, CaseEvent.event_type.in_(STAFF_EVENTS))
        .order_by(CaseEvent.sequence)
    )
    return replay([(kind, actor, payload) for kind, actor, payload in rows])


class StaffDesk:
    def __init__(self, session: AsyncSession, now: datetime, staff_id: str) -> None:
        self.session = session
        self.now = now
        self.staff_id = staff_id

    async def _locked_case(self, case_id: UUID) -> Case:
        case = await self.session.scalar(
            select(Case)
            .where(Case.id == case_id)
            .with_for_update(of=Case)
            .execution_options(populate_existing=True)
        )
        if case is None:
            raise StaffNotFound("Case not found.")
        return case

    async def _append(self, case: Case, event_type: str, payload: dict[str, Any]) -> None:
        last = await self.session.scalar(
            select(func.coalesce(func.max(CaseEvent.sequence), 0)).where(
                CaseEvent.case_id == case.id
            )
        )
        self.session.add(
            CaseEvent(
                case_id=case.id,
                sequence=(last or 0) + 1,
                event_type=event_type,
                schema_version=1,
                actor_type="staff",
                actor_id=self.staff_id,
                payload=payload,
                occurred_at=self.now,
            )
        )
        await self.session.flush()

    async def claim(self, case_id: UUID, lease_seconds: int = DEFAULT_LEASE_SECONDS) -> StaffStatus:
        """Take the case for a while. Claiming again as the holder renews the lease."""
        case = await self._locked_case(case_id)
        if case.state != CaseState.ESCALATED:
            raise CaseConflict("Only escalated cases can be claimed.")
        status = await staff_status(self.session, case_id)
        if status.closed:
            raise CaseConflict("This case is already closed.")
        holder = status.active_holder(self.now)
        if holder is not None and holder != self.staff_id:
            raise CaseConflict(f"Claimed by {holder} until {status.lease_expires_at}.")
        expires = self.now + timedelta(seconds=lease_seconds)
        await self._append(case, CLAIMED, {"lease_expires_at": expires.isoformat()})
        return StaffStatus(self.staff_id, expires)

    async def _require_claim(self, case_id: UUID) -> tuple[Case, StaffStatus]:
        case = await self._locked_case(case_id)
        status = await staff_status(self.session, case_id)
        if status.active_holder(self.now) != self.staff_id:
            raise CaseConflict("Claim this case first; you do not hold a live claim on it.")
        return case, status

    async def release(self, case_id: UUID, note: str) -> StaffStatus:
        """Give the case back to the queue."""
        case, _ = await self._require_claim(case_id)
        await self._append(case, RELEASED, {"note": note})
        return StaffStatus()

    async def message(self, case_id: UUID, text: str) -> StaffStatus:
        """Say something to the customer. Only the person holding the case may."""
        case, status = await self._require_claim(case_id)
        await self._append(case, MESSAGE, {"text": text})
        return status

    async def close(
        self,
        case_id: UUID,
        resolution: Resolution,
        note: str,
        customer_message: str | None = None,
    ) -> StaffStatus:
        """Record the human outcome and take the case off the queue. Closing twice is safe.

        The note is internal; only ``customer_message`` is shown to the customer.
        """
        case = await self._locked_case(case_id)
        status = await staff_status(self.session, case_id)
        if status.closed:
            if status.closed_by == self.staff_id and status.resolution == resolution:
                return status
            raise CaseConflict("This case is already closed.")
        if status.active_holder(self.now) != self.staff_id:
            raise CaseConflict("Claim this case first; you do not hold a live claim on it.")
        await self._append(
            case,
            CLOSED,
            {"resolution": resolution, "note": note, "customer_message": customer_message},
        )
        return StaffStatus(closed_by=self.staff_id, resolution=resolution)
