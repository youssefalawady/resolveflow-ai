"""Staff endpoints: the escalation queue, one case, and claim / release / close.

Access: a bearer token (``STAFF_TOKEN``) plus a self-declared ``X-Staff-Id``. With no token set
the routes exist only in development and test. Nothing here changes money, stock or the case state.
"""

import hmac
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.agents.contracts import AgentRole
from resolveflow_api.agents.events import load_agent_state
from resolveflow_api.config import get_settings
from resolveflow_api.domain import staff as desk
from resolveflow_api.domain.case_state import CaseConflict, CaseState
from resolveflow_api.models import Case, CaseEvent, CaseIssue, Order, OrderLine
from resolveflow_api.routes.complaints import sessions

router = APIRouter(prefix="/staff", tags=["staff"])
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
PRIORITY_ORDER = {"high": 0, "normal": 1}


def staff_identity(
    staff_id: Annotated[str, Header(alias="X-Staff-Id", min_length=1, max_length=40)],
    authorization: Annotated[str | None, Header()] = None,
) -> str:
    settings = get_settings()
    token = settings.staff_token.get_secret_value() if settings.staff_token else None
    if token is None:
        if settings.app_env not in {"development", "test"}:
            raise HTTPException(status_code=404, detail="Not found.")
        return staff_id
    supplied = authorization.removeprefix("Bearer ") if authorization else ""
    if not hmac.compare_digest(supplied.encode(), token.encode()):
        raise HTTPException(status_code=401, detail="Staff access required.")
    return staff_id


async def staff_session(_: Annotated[str, Depends(staff_identity)]) -> AsyncIterator[AsyncSession]:
    async with sessions() as session:
        yield session


def staff_clock() -> datetime:
    return datetime.now(UTC)


Staff = Annotated[str, Depends(staff_identity)]
Session = Annotated[AsyncSession, Depends(staff_session)]
Clock = Annotated[datetime, Depends(staff_clock)]


class ClaimStatus(BaseModel):
    claimed_by: str | None = None
    lease_expires_at: datetime | None = None
    closed_by: str | None = None
    resolution: str | None = None

    @classmethod
    def of(cls, status: desk.StaffStatus, now: datetime) -> "ClaimStatus":
        return cls(
            claimed_by=status.active_holder(now),
            lease_expires_at=status.lease_expires_at if status.active_holder(now) else None,
            closed_by=status.closed_by,
            resolution=status.resolution,
        )


class QueueItem(BaseModel):
    case_id: UUID
    case_number: str
    reason: str | None
    priority: str
    escalated_at: datetime | None
    language: str
    claim: ClaimStatus


class Queue(BaseModel):
    items: list[QueueItem]


class TimelineEntry(BaseModel):
    sequence: int
    event_type: str
    actor_type: str
    occurred_at: datetime


class AgentNote(BaseModel):
    role: AgentRole
    summary: str
    missing_evidence: list[str]
    conflicts: list[str]


class CaseDetail(BaseModel):
    case_id: UUID
    case_number: str
    state: str
    language: str
    order_number: str | None
    issue_type: str | None
    item: str | None
    quantity: int | None
    reason: str | None
    priority: str
    handoff_note: str | None
    agent_notes: list[AgentNote]
    claim: ClaimStatus
    timeline: list[TimelineEntry]


class ClaimRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lease_seconds: Annotated[int, Field(strict=True, ge=60, le=3600)] = desk.DEFAULT_LEASE_SECONDS


class ReleaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: Note


class CloseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resolution: desk.Resolution
    note: Note


def escalation_of(events: list[CaseEvent]) -> tuple[str | None, str, datetime | None]:
    for event in reversed(events):
        if event.event_type == "case.transitioned" and event.payload.get("to") == "ESCALATED":
            return (
                event.payload.get("reason"),
                str(event.payload.get("priority", "high")),
                event.occurred_at,
            )
    return None, "high", None


def conflict(error: CaseConflict) -> HTTPException:
    return HTTPException(status_code=409, detail=str(error))


@router.get("/queue")
async def queue(
    _: Staff,
    session: Session,
    now: Clock,
    include_closed: Annotated[bool, Query()] = False,
) -> Queue:
    """Escalated cases, high priority first and oldest first within a priority."""
    cases = (await session.scalars(select(Case).where(Case.state == CaseState.ESCALATED))).all()
    by_case: dict[UUID, list[CaseEvent]] = {case.id: [] for case in cases}
    if by_case:
        rows = await session.scalars(
            select(CaseEvent)
            .where(
                CaseEvent.case_id.in_(by_case),
                CaseEvent.event_type.in_(["case.transitioned", *desk.STAFF_EVENTS]),
            )
            .order_by(CaseEvent.case_id, CaseEvent.sequence)
        )
        for event in rows:
            by_case[event.case_id].append(event)
    items: list[QueueItem] = []
    for case in cases:
        events = by_case[case.id]
        status = desk.replay(
            [(e.event_type, e.actor_id, e.payload) for e in events if e.actor_type == "staff"]
        )
        if status.closed and not include_closed:
            continue
        reason, priority, escalated_at = escalation_of(events)
        items.append(
            QueueItem(
                case_id=case.id,
                case_number=case.case_number,
                reason=reason,
                priority=priority,
                escalated_at=escalated_at,
                language=case.language,
                claim=ClaimStatus.of(status, now),
            )
        )
    items.sort(
        key=lambda item: (
            PRIORITY_ORDER.get(item.priority, 9),
            item.escalated_at or datetime.max.replace(tzinfo=UTC),
            item.case_number,
        )
    )
    return Queue(items=items)


@router.get("/cases/{case_id}")
async def case_detail(case_id: UUID, _: Staff, session: Session, now: Clock) -> CaseDetail:
    case = await session.get(Case, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found.")
    events = list(
        (
            await session.scalars(
                select(CaseEvent).where(CaseEvent.case_id == case_id).order_by(CaseEvent.sequence)
            )
        ).all()
    )
    issue = await session.scalar(select(CaseIssue).where(CaseIssue.case_id == case_id))
    order = await session.get(Order, case.order_id) if case.order_id else None
    line = (
        await session.get(OrderLine, issue.order_line_id) if issue and issue.order_line_id else None
    )
    agent_state = await load_agent_state(session, case_id)
    notes = [
        AgentNote(
            role=role,
            summary=stored.finding.draft.summary,
            missing_evidence=list(stored.finding.draft.missing_evidence),
            conflicts=list(stored.finding.draft.conflicts),
        )
        for role, stored in agent_state.findings.items()
        if role != AgentRole.ESCALATION
    ]
    handoff = agent_state.findings.get(AgentRole.ESCALATION)
    reason, priority, _escalated_at = escalation_of(events)
    status = desk.replay(
        [(e.event_type, e.actor_id, e.payload) for e in events if e.actor_type == "staff"]
    )
    return CaseDetail(
        case_id=case.id,
        case_number=case.case_number,
        state=case.state,
        language=case.language,
        order_number=order.order_number if order else None,
        issue_type=issue.issue_type if issue else None,
        item=line.description if line else None,
        quantity=issue.quantity if issue else None,
        reason=reason,
        priority=priority,
        handoff_note=handoff.finding.draft.summary if handoff else None,
        agent_notes=notes,
        claim=ClaimStatus.of(status, now),
        timeline=[
            TimelineEntry(
                sequence=e.sequence,
                event_type=e.event_type,
                actor_type=e.actor_type,
                occurred_at=e.occurred_at,
            )
            for e in events
        ],
    )


async def act(
    session: AsyncSession, action: Callable[[], Awaitable[desk.StaffStatus]]
) -> desk.StaffStatus:
    """Run one desk action in a transaction and translate its errors."""
    try:
        async with session.begin():
            return await action()
    except desk.StaffNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except CaseConflict as error:
        raise conflict(error) from error


@router.post("/cases/{case_id}/claim")
async def claim_case(
    case_id: UUID, body: ClaimRequest, staff_id: Staff, session: Session, now: Clock
) -> ClaimStatus:
    """Take the case for a lease. The same person claiming again renews it."""
    status = await act(
        session, lambda: desk.StaffDesk(session, now, staff_id).claim(case_id, body.lease_seconds)
    )
    return ClaimStatus.of(status, now)


@router.post("/cases/{case_id}/release")
async def release_case(
    case_id: UUID, body: ReleaseRequest, staff_id: Staff, session: Session, now: Clock
) -> ClaimStatus:
    """Put the case back in the queue, with a note for whoever takes it next."""
    status = await act(
        session, lambda: desk.StaffDesk(session, now, staff_id).release(case_id, body.note)
    )
    return ClaimStatus.of(status, now)


@router.post("/cases/{case_id}/close")
async def close_case(
    case_id: UUID, body: CloseRequest, staff_id: Staff, session: Session, now: Clock
) -> ClaimStatus:
    """Record the human outcome and take the case off the queue."""
    status = await act(
        session,
        lambda: desk.StaffDesk(session, now, staff_id).close(case_id, body.resolution, body.note),
    )
    return ClaimStatus.of(status, now)
