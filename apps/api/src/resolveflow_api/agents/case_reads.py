"""Read handlers bound to one case.

An agent never passes an order number, SKU or payment ID. The IDs are fixed here, from
the stored case, so a role can only read records that belong to its own case. Every
handler goes through the A2 department read interfaces with the matching department role,
so those capability checks still apply.

Handlers share one ``AsyncSession``. Do not run them concurrently on the same session.
"""

from dataclasses import asdict, is_dataclass
from datetime import datetime
from enum import Enum
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.agents.contracts import AgentRole
from resolveflow_api.agents.tools import ReadHandler, ReadTool, RoleTools
from resolveflow_api.departments.capabilities import DepartmentRole
from resolveflow_api.departments.delivery import DeliveryDepartment
from resolveflow_api.departments.finance import FinanceDepartment
from resolveflow_api.departments.orders import OrderDepartment
from resolveflow_api.departments.warehouse import WarehouseDepartment
from resolveflow_api.models import (
    Case,
    CaseEvent,
    CaseIssue,
    Evidence,
    Order,
    OrderLine,
    Payment,
)

# Fields that identify the customer or the payment method are not needed to judge a case.
_HIDDEN_FIELDS = frozenset({"customer_id", "customer_external_ref", "method_masked"})
_POLICY_EVENTS = ("case.policy_rechecked", "case.policy_evaluated")
_MAX_PAYMENTS = 5


class CaseReadError(LookupError):
    """The case does not exist or has no confirmed order."""


def to_json(value: object) -> JsonValue:
    """Turn department views and ORM values into plain JSON data."""
    if is_dataclass(value) and not isinstance(value, type):
        return to_json(asdict(value))
    if isinstance(value, dict):
        return {str(key): to_json(item) for key, item in value.items() if key not in _HIDDEN_FIELDS}
    if isinstance(value, (list, tuple)):
        return [to_json(item) for item in value]
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return str(value.value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    raise TypeError(f"Cannot convert {type(value).__name__} to JSON.")


async def case_brief(session: AsyncSession, case_id: UUID) -> dict[str, JsonValue]:
    """Short, code-built facts every role may see: what is claimed, not who or why.

    It leaves out the customer's own words (untrusted text) and everything that identifies them.
    """
    issue = await session.scalar(select(CaseIssue).where(CaseIssue.case_id == case_id))
    if issue is None:
        return {"issue": None}
    line = (
        await session.get(OrderLine, issue.order_line_id)
        if issue.order_line_id is not None
        else None
    )
    return {
        "issue": {
            "issue_type": issue.issue_type,
            "scope": "order_line" if line is not None else "whole_order",
            "sku": line.sku if line is not None else None,
            "claimed_quantity": issue.quantity,
        }
    }


async def case_read_handlers(session: AsyncSession, case_id: UUID) -> dict[ReadTool, ReadHandler]:
    """Build the read handlers for a stored case. Fails if the case has no order."""
    case = await session.get(Case, case_id)
    if case is None or case.order_id is None:
        raise CaseReadError("Case not found or has no confirmed order.")
    order_id = case.order_id
    issue = await session.scalar(select(CaseIssue).where(CaseIssue.case_id == case_id))
    line = (
        await session.get(OrderLine, issue.order_line_id)
        if issue is not None and issue.order_line_id is not None
        else None
    )
    sku = line.sku if line is not None else None

    async def case_read() -> JsonValue:
        current = await session.get(Case, case_id, populate_existing=True)
        if current is None:
            raise CaseReadError("Case not found.")
        stopped = None
        if current.state == "ESCALATED":
            stopped = await session.scalar(
                select(CaseEvent.payload)
                .where(CaseEvent.case_id == case_id, CaseEvent.event_type == "case.transitioned")
                .order_by(CaseEvent.sequence.desc())
                .limit(1)
            )
        return to_json(
            {
                "case": {
                    "escalation_reason": stopped.get("reason") if stopped else None,
                    "case_id": current.id,
                    "case_number": current.case_number,
                    "state": current.state,
                    "state_version": current.state_version,
                    "language": current.language,
                    "policy_version": current.policy_version,
                },
                "issue": None
                if issue is None
                else {
                    "issue_type": issue.issue_type,
                    "order_line_id": issue.order_line_id,
                    "sku": sku,
                    "quantity": issue.quantity,
                    "customer_text": issue.description,
                },
            }
        )

    async def evidence_read() -> JsonValue:
        rows = await session.scalars(
            select(Evidence)
            .where(Evidence.case_id == case_id)
            .order_by(Evidence.collected_at, Evidence.id)
        )
        return to_json(
            {
                "evidence": [
                    {
                        "evidence_id": row.id,
                        "kind": row.kind,
                        "source_system": row.source_system,
                        "observed_at": row.observed_at,
                        "supersedes_id": row.supersedes_id,
                        "payload": row.payload,
                    }
                    for row in rows
                ]
            }
        )

    async def order_read() -> JsonValue:
        order_number = await session.scalar(select(Order.order_number).where(Order.id == order_id))
        if order_number is None:
            return {"order": None}
        view = await OrderDepartment(session).get_order(
            DepartmentRole.ORDER, order_number=order_number
        )
        return to_json({"order": view})

    async def delivery_read() -> JsonValue:
        view = await DeliveryDepartment(session).get_delivery(
            DepartmentRole.DELIVERY, order_id=order_id
        )
        return to_json({"delivery": view})

    async def inventory_read() -> JsonValue:
        if sku is None:
            return {"inventory": None}
        view = await WarehouseDepartment(session).get_inventory(DepartmentRole.WAREHOUSE, sku=sku)
        return to_json({"inventory": view})

    async def payment_read() -> JsonValue:
        payment_ids = (
            await session.scalars(
                select(Payment.id).where(Payment.order_id == order_id).limit(_MAX_PAYMENTS)
            )
        ).all()
        finance = FinanceDepartment(session)
        views = [
            await finance.get_payment(DepartmentRole.FINANCE, payment_id=payment_id)
            for payment_id in payment_ids
        ]
        return to_json({"payments": [view for view in views if view is not None]})

    async def policy_decision_read() -> JsonValue:
        event = await session.scalar(
            select(CaseEvent)
            .where(CaseEvent.case_id == case_id, CaseEvent.event_type.in_(_POLICY_EVENTS))
            .order_by(CaseEvent.sequence.desc())
            .limit(1)
        )
        if event is None:
            return {"decision": None}
        return to_json(
            {
                "event_id": event.id,
                "event_type": event.event_type,
                "decision": event.payload.get("decision"),
                "evidence_id": event.payload.get("evidence_id"),
            }
        )

    return {
        ReadTool.CASE_READ: case_read,
        ReadTool.EVIDENCE_READ: evidence_read,
        ReadTool.ORDER_READ: order_read,
        ReadTool.DELIVERY_READ: delivery_read,
        ReadTool.INVENTORY_READ: inventory_read,
        ReadTool.PAYMENT_READ: payment_read,
        ReadTool.POLICY_DECISION_READ: policy_decision_read,
    }


async def bind_case_tools(session: AsyncSession, case_id: UUID, role: AgentRole) -> RoleTools:
    """Return the tools one role may use, all bound to ``case_id``."""
    return RoleTools(role, await case_read_handlers(session, case_id))
