"""Collect authoritative facts through the department read interfaces."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, cast
from uuid import UUID

from sqlalchemy import or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.actions import params_hash
from resolveflow_api.departments.capabilities import DepartmentRole
from resolveflow_api.departments.delivery import DeliveryDepartment
from resolveflow_api.departments.finance import FinanceDepartment, PaymentView
from resolveflow_api.departments.orders import OrderLineView, OrderView
from resolveflow_api.departments.warehouse import WarehouseDepartment
from resolveflow_api.models import Action, Case, CaseIssue, Evidence, Payment, Refund
from resolveflow_api.policies.evaluator import Facts, IssueType


@dataclass(frozen=True)
class Investigation:
    facts: Facts
    payment: PaymentView | None
    evidence_id: UUID


async def investigate(
    session: AsyncSession,
    case: Case,
    issue: CaseIssue,
    order: OrderView,
    line: OrderLineView | None,
    *,
    now: datetime,
    waiver_skus: Sequence[str],
    own_reserved: int = 0,
) -> Investigation:
    delivery = await DeliveryDepartment(session).get_delivery(
        DepartmentRole.DELIVERY, order_id=order.id
    )
    payment_ids = (
        await session.scalars(select(Payment.id).where(Payment.order_id == order.id).limit(2))
    ).all()
    payment = None
    if len(payment_ids) == 1:
        payment = await FinanceDepartment(session).get_payment(
            DepartmentRole.FINANCE, payment_id=payment_ids[0]
        )
        if payment is not None and payment.currency != order.currency:
            payment = None

    inventory = (
        await WarehouseDepartment(session).get_inventory(DepartmentRole.WAREHOUSE, sku=line.sku)
        if line is not None
        else None
    )
    quantity = issue.quantity or 0
    prior_case_action = await session.scalar(
        select(Action.id)
        .join(CaseIssue, CaseIssue.case_id == Action.case_id)
        .where(
            CaseIssue.order_id == order.id,
            CaseIssue.case_id != case.id,
            or_(CaseIssue.order_line_id == issue.order_line_id, CaseIssue.order_line_id.is_(None))
            if issue.order_line_id is not None
            else true(),
            Action.action_type.in_(("refund", "create_shipment", "reserve_stock")),
            Action.state.in_(("PLANNED", "IN_PROGRESS", "SUCCEEDED", "OUTCOME_UNKNOWN")),
        )
        .limit(1)
    )
    prior_line_refund = None
    if payment is not None:
        prior_line_refund = await session.scalar(
            select(Refund.id)
            .where(
                Refund.payment_id == payment.id,
                or_(Refund.order_line_id == line.id, Refund.order_line_id.is_(None))
                if line is not None
                else true(),
            )
            .limit(1)
        )
    damage = delivery is not None and delivery.carrier_damage_event
    packing = delivery is not None and delivery.warehouse_packing_exception
    missing = line is not None and line.quantity - line.delivered_quantity >= quantity
    supporting = {
        "damaged": damage or packing,
        "missing_item": packing and missing,
        "wrong_item": packing,
    }.get(issue.issue_type, False)

    # The data model describes one delivery per order. Split/uncertain deliveries require review.
    delivery_status = delivery.status if delivery else "PENDING"
    normalized_status = cast(Literal["PENDING", "IN_TRANSIT", "DELIVERED", "LOST"], delivery_status)
    conflict = (
        len(payment_ids) > 1
        or (len(payment_ids) == 1 and payment is None)
        or (issue.issue_type == "missing_item" and delivery_status == "DELIVERED" and not missing)
        or (
            issue.issue_type == "damaged"
            and delivery_status == "DELIVERED"
            and line is not None
            and line.delivered_quantity < quantity
        )
    )
    facts = Facts(
        issue_type=cast(IssueType, issue.issue_type),
        now=now,
        reported_at=issue.created_at,
        promised_at=order.promised_delivery_at,
        delivered_at=delivery.delivered_at if delivery else None,
        tracking_at=delivery.last_tracking_at if delivery else None,
        estimated_at=delivery.estimated_delivery_at if delivery else None,
        delivery_status=normalized_status,
        currency=order.currency,
        affected_value_minor=line.unit_price_minor * quantity if line else 0,
        unrefunded_minor=payment.refundable_minor if payment else 0,
        delivery_fee_minor=order.delivery_fee_minor,
        ownership_confirmed=case.customer_id == order.customer_id,
        affected_subject_confirmed=line is not None or issue.issue_type == "late",
        description_present=bool(issue.description),
        supporting_evidence=supporting,
        conflict=conflict,
        prior_remedy=prior_case_action is not None or prior_line_refund is not None,
        stock_available=inventory is not None and inventory.available + own_reserved >= quantity,
        shipping_supported=delivery is not None and delivery.address_confirmed,
        return_waived=(
            issue.issue_type == "damaged"
            and damage
            and line is not None
            and line.sku in waiver_skus
        ),
        parcel_in_transit=delivery_status == "IN_TRANSIT",
    )
    payload = facts.model_dump(mode="json")
    payload["sources"] = {
        "order_id": str(order.id),
        "payment_id": str(payment.id) if payment else None,
        "sku": line.sku if line else None,
    }
    content_hash = params_hash(payload)
    evidence = await session.scalar(
        select(Evidence).where(Evidence.case_id == case.id, Evidence.content_hash == content_hash)
    )
    if evidence is None:
        evidence = Evidence(
            case_id=case.id,
            kind="policy_facts",
            source_system="departments",
            source_record_id=str(order.id),
            observed_at=now,
            payload=payload,
            content_hash=content_hash,
        )
        session.add(evidence)
        await session.flush()
    return Investigation(facts=facts, payment=payment, evidence_id=evidence.id)
