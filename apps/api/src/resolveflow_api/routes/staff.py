"""Staff endpoints: the escalation queue, one case, and claim / release / close.

Access: a bearer token (``STAFF_TOKEN``) plus a self-declared ``X-Staff-Id``. With no token set
the routes exist only in development and test. Nothing here changes money, stock or the case state.
"""

import hmac
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated, Any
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
from resolveflow_api.domain.desk_chat import DeskMessage, messages_of
from resolveflow_api.domain.staff_guide import Guide, guide_for
from resolveflow_api.models import (
    Case,
    CaseEvent,
    CaseIssue,
    Customer,
    Delivery,
    InventoryItem,
    Order,
    OrderLine,
    Payment,
    Shipment,
)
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
    order_number: str | None
    customer: str
    reason: str | None
    problem: str
    problem_ar: str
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
    actor_id: str = ""
    detail: dict[str, Any] = {}


class CaseRow(BaseModel):
    case_id: UUID
    case_number: str
    state: str
    language: str
    order_number: str | None
    issue_type: str | None
    customer: str | None
    created_at: datetime
    updated_at: datetime
    agents_done: int
    agents_planned: int


class CaseList(BaseModel):
    items: list[CaseRow]


class AgentStatus(BaseModel):
    role: str
    status: str  # planned | done | failed
    summary: str | None = None
    missing_evidence: list[str] = []
    conflicts: list[str] = []
    recommended_remedy: str | None = None
    failure: str | None = None


class OfferItem(BaseModel):
    remedy: str
    amount_minor: int
    currency: str
    quantity: int | None
    destination_masked: str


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
    customer: str | None = None
    description: str | None = None
    decision: dict[str, Any] | None = None
    offers: list[OfferItem] = []
    agents: list[AgentStatus] = []
    reconciliation: dict[str, Any] | None = None
    guide: Guide | None = None  # only for escalated cases
    messages: list[DeskMessage] = []


class StockItem(BaseModel):
    sku: str
    description: str
    unit_price_minor: int
    on_hand: int
    reserved: int
    available: int


class StaffOrderLine(BaseModel):
    description: str
    quantity: int
    delivered_quantity: int


class StaffOrder(BaseModel):
    """One order with what the departments hold about it."""

    order_number: str
    customer: str
    placed_at: datetime
    currency: str
    lines: list[StaffOrderLine]
    delivery: str | None
    carrier_damage: bool
    packing_exception: bool
    paid_minor: int
    refunded_minor: int
    replacements: list[str]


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
    customer_message: Note | None = None


class MessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Note


def escalation_of(events: list[CaseEvent]) -> tuple[str | None, str, datetime | None]:
    for event in reversed(events):
        if event.event_type == "case.transitioned" and event.payload.get("to") == "ESCALATED":
            return (
                event.payload.get("reason"),
                str(event.payload.get("priority", "high")),
                event.occurred_at,
            )
    return None, "high", None


SHOWN = {
    "case.transitioned": ("from", "to", "reason", "priority"),
    "agent.plan": ("round", "roles", "reason"),
    "agent.reconciled": ("escalate", "reason", "notes"),
    "agent.role_failed": ("role", "error", "reason"),
    "action.succeeded": ("action_type", "state", "attempt_no"),
    "action.failed": ("action_type", "state", "attempt_no", "error_code"),
    "complaint.submitted": ("order_confirmed",),
}


def event_detail(event: CaseEvent) -> dict[str, Any]:
    """The few payload fields a person needs to follow the case; never ids or card data."""
    payload = event.payload or {}
    if event.event_type in {"case.policy_evaluated", "case.policy_rechecked"}:
        decision = payload.get("decision") or {}
        keys = ("eligible", "reason_codes", "permitted_remedies", "escalates")
        return {key: decision.get(key) for key in keys}
    if event.event_type == "case.proposals":
        return {
            "proposals": [
                {key: p.get(key) for key in ("remedy", "amount_minor", "currency")}
                for p in payload.get("proposals", [])
            ]
        }
    if event.event_type == "agent.finding":
        draft = (payload.get("finding") or {}).get("draft") or {}
        keys = ("summary", "missing_evidence", "conflicts", "recommended_remedy")
        return {key: draft.get(key) for key in keys}
    if event.event_type.startswith("action."):
        payload = {
            key: payload.get(key) for key in SHOWN.get(event.event_type, SHOWN["action.failed"])
        }
        return payload
    return {key: payload[key] for key in SHOWN.get(event.event_type, ()) if key in payload}


def agent_board(events: list[CaseEvent]) -> list[AgentStatus]:
    """Every agent the coordinator planned, and how far each one got."""
    board: dict[str, AgentStatus] = {}
    for event in events:
        if event.event_type == "agent.plan":
            for role in event.payload.get("roles", []):
                board.setdefault(role, AgentStatus(role=role, status="planned"))
        elif event.event_type == "agent.finding":
            detail = event_detail(event)
            board[event.actor_id] = AgentStatus(
                role=event.actor_id,
                status="done",
                summary=detail.get("summary"),
                missing_evidence=list(detail.get("missing_evidence") or []),
                conflicts=list(detail.get("conflicts") or []),
                recommended_remedy=detail.get("recommended_remedy"),
            )
        elif event.event_type == "agent.role_failed":
            role = str(event.payload.get("role") or event.actor_id)
            board[role] = AgentStatus(
                role=role, status="failed", failure=str(event.payload.get("error") or "")
            )
    return list(board.values())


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
    cases = (
        await session.execute(
            select(Case, Customer.name, Order.order_number)
            .join(Customer, Case.customer_id == Customer.id)
            .outerjoin(Order, Case.order_id == Order.id)
            .where(Case.state == CaseState.ESCALATED)
        )
    ).all()
    by_case: dict[UUID, list[CaseEvent]] = {case.id: [] for case, _, _ in cases}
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
    for case, customer, order_number in cases:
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
                order_number=order_number,
                customer=customer,
                reason=reason,
                problem=guide_for(reason).problem,
                problem_ar=guide_for(reason).problem_ar,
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


@router.get("/cases")
async def all_cases(
    _: Staff,
    session: Session,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> CaseList:
    """Every case, newest first, with how far its agent review got. For the operations view."""
    cases = (
        await session.scalars(select(Case).order_by(Case.created_at.desc()).limit(limit))
    ).all()
    ids = [case.id for case in cases]
    issues = {
        issue.case_id: issue
        for issue in (
            await session.scalars(select(CaseIssue).where(CaseIssue.case_id.in_(ids)))
        ).all()
    }
    orders = {
        order.id: order
        for order in (
            await session.scalars(
                select(Order).where(Order.id.in_([c.order_id for c in cases if c.order_id]))
            )
        ).all()
    }
    customers = {
        customer.id: customer
        for customer in (
            await session.scalars(
                select(Customer).where(
                    Customer.id.in_([c.customer_id for c in cases if c.customer_id])
                )
            )
        ).all()
    }
    agent_events: dict[UUID, list[CaseEvent]] = {case_id: [] for case_id in ids}
    for event in (
        await session.scalars(
            select(CaseEvent)
            .where(CaseEvent.case_id.in_(ids), CaseEvent.event_type.like("agent.%"))
            .order_by(CaseEvent.sequence)
        )
    ).all():
        agent_events[event.case_id].append(event)
    rows = []
    for case in cases:
        board = agent_board(agent_events[case.id])
        issue = issues.get(case.id)
        order = orders.get(case.order_id) if case.order_id else None
        customer = customers.get(case.customer_id) if case.customer_id else None
        rows.append(
            CaseRow(
                case_id=case.id,
                case_number=case.case_number,
                state=case.state,
                language=case.language,
                order_number=order.order_number if order else None,
                issue_type=issue.issue_type if issue else None,
                customer=customer.name if customer else None,
                created_at=case.created_at,
                updated_at=case.updated_at,
                agents_done=sum(a.status == "done" for a in board),
                agents_planned=len(board),
            )
        )
    return CaseList(items=rows)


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
    customer = await session.get(Customer, case.customer_id) if case.customer_id else None
    decision = next(
        (
            event_detail(e)
            for e in reversed(events)
            if e.event_type in {"case.policy_evaluated", "case.policy_rechecked"}
        ),
        None,
    )
    offered = next((e for e in reversed(events) if e.event_type == "case.proposals"), None)
    offers = [
        OfferItem(
            remedy=str(p.get("remedy")),
            amount_minor=int(p.get("amount_minor") or 0),
            currency=str(p.get("currency") or ""),
            quantity=p.get("quantity"),
            destination_masked=str(p.get("destination_masked") or ""),
        )
        for p in (offered.payload.get("proposals", []) if offered else [])
    ]
    reconciled = next((e for e in reversed(events) if e.event_type == "agent.reconciled"), None)
    return CaseDetail(
        customer=customer.name if customer else None,
        description=issue.description if issue else None,
        decision=decision,
        offers=offers,
        agents=agent_board(events),
        reconciliation=event_detail(reconciled) if reconciled else None,
        guide=guide_for(reason) if case.state == CaseState.ESCALATED else None,
        messages=messages_of(events),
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
                actor_id=e.actor_id,
                detail=event_detail(e),
            )
            for e in events
        ],
    )


@router.get("/inventory")
async def inventory(_: Staff, session: Session) -> list[StockItem]:
    """Stock as the warehouse holds it now. Read only."""
    items = (await session.scalars(select(InventoryItem).order_by(InventoryItem.sku))).all()
    return [
        StockItem(
            sku=item.sku,
            description=item.description,
            unit_price_minor=item.unit_price_minor,
            on_hand=item.on_hand,
            reserved=item.reserved,
            available=item.on_hand - item.reserved,
        )
        for item in items
    ]


@router.get("/orders")
async def all_orders(
    _: Staff,
    session: Session,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[StaffOrder]:
    """The newest orders with delivery, payment and replacement facts. Read only."""
    rows = (
        await session.execute(
            select(Order, Customer.name, Delivery)
            .join(Customer, Order.customer_id == Customer.id)
            .outerjoin(Delivery, Delivery.order_id == Order.id)
            .order_by(Order.created_at.desc(), Order.order_number)
            .limit(limit)
        )
    ).all()
    ids = [order.id for order, _name, _delivery in rows]
    lines: dict[UUID, list[StaffOrderLine]] = {order_id: [] for order_id in ids}
    for line in await session.scalars(
        select(OrderLine).where(OrderLine.order_id.in_(ids)).order_by(OrderLine.line_no)
    ):
        lines[line.order_id].append(
            StaffOrderLine(
                description=line.description,
                quantity=line.quantity,
                delivered_quantity=line.delivered_quantity,
            )
        )
    paid = dict.fromkeys(ids, 0)
    refunded = dict.fromkeys(ids, 0)
    for payment in await session.scalars(select(Payment).where(Payment.order_id.in_(ids))):
        paid[payment.order_id] += payment.amount_minor
        refunded[payment.order_id] += payment.refunded_minor
    replacements: dict[UUID, list[str]] = {order_id: [] for order_id in ids}
    for shipment in await session.scalars(
        select(Shipment).where(Shipment.order_id.in_(ids), Shipment.kind == "REPLACEMENT")
    ):
        replacements[shipment.order_id].append(
            f"{shipment.sku} x{shipment.quantity} {shipment.status}"
        )
    return [
        StaffOrder(
            order_number=order.order_number,
            customer=name,
            placed_at=order.placed_at,
            currency=order.currency,
            lines=lines[order.id],
            delivery=delivery.status if delivery else None,
            carrier_damage=bool(delivery and delivery.carrier_damage_event),
            packing_exception=bool(delivery and delivery.warehouse_packing_exception),
            paid_minor=paid[order.id],
            refunded_minor=refunded[order.id],
            replacements=replacements[order.id],
        )
        for order, name, delivery in rows
    ]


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


@router.post("/cases/{case_id}/message")
async def message_customer(
    case_id: UUID, body: MessageRequest, staff_id: Staff, session: Session, now: Clock
) -> ClaimStatus:
    """Say something to the customer, who hears it on the call or reads it in the store."""
    status = await act(
        session, lambda: desk.StaffDesk(session, now, staff_id).message(case_id, body.text)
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
        lambda: desk.StaffDesk(session, now, staff_id).close(
            case_id, body.resolution, body.note, body.customer_message
        ),
    )
    return ClaimStatus.of(status, now)
