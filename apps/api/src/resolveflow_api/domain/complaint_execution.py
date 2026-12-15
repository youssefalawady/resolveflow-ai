"""Execute agreed remedies through the departmental action ledger."""

from uuid import UUID, uuid4

from sqlalchemy import select

from resolveflow_api.actions import ActionOutcome, MutationAuthorization, get_action_status
from resolveflow_api.departments.capabilities import DepartmentRole
from resolveflow_api.departments.delivery import DeliveryDepartment
from resolveflow_api.departments.finance import FinanceDepartment, RefundScope
from resolveflow_api.departments.orders import OrderDepartment
from resolveflow_api.departments.warehouse import WarehouseDepartment
from resolveflow_api.domain.case_state import CaseConflict, CaseState
from resolveflow_api.domain.complaint_contracts import Agreement, Proposal
from resolveflow_api.domain.complaint_investigation import Investigation, investigate
from resolveflow_api.domain.complaint_store import ComplaintNotFound, ComplaintStore
from resolveflow_api.failures import FailureInjector
from resolveflow_api.models import Case, CaseIssue, Order
from resolveflow_api.policies.evaluator import Policy, Remedy, evaluate

REFUNDS = {Remedy.REFUND, Remedy.DELIVERY_FEE_REFUND}


def make_proposal(issue: CaseIssue, snapshot: Investigation, remedy: Remedy) -> Proposal:
    facts, payment = snapshot.facts, snapshot.payment
    item = remedy in {Remedy.REFUND, Remedy.REPLACEMENT}
    return Proposal(
        proposal_id=uuid4(),
        remedy=remedy,
        amount_minor=(
            facts.delivery_fee_minor
            if remedy == Remedy.DELIVERY_FEE_REFUND
            else facts.affected_value_minor
            if item
            else 0
        ),
        currency=facts.currency,
        order_line_id=issue.order_line_id if item else None,
        quantity=issue.quantity if item else None,
        payment_id=payment.id if payment is not None and remedy in REFUNDS else None,
        destination_masked=(
            payment.method_masked
            if payment is not None and remedy in REFUNDS
            else "original order address"
            if remedy == Remedy.REPLACEMENT
            else ""
        ),
        estimated_delivery_at=(
            facts.estimated_at.isoformat()
            if remedy == Remedy.STATUS_UPDATE and facts.estimated_at
            else None
        ),
    )


def reservation_id(action: ActionOutcome) -> UUID:
    reference = (action.result or {}).get("reservation_id")
    if not isinstance(reference, str):
        raise CaseConflict("No durable reservation reference exists.")
    return UUID(reference)


async def compensate(
    store: ComplaintStore,
    case: Case,
    warehouse: WarehouseDepartment,
    reserve: ActionOutcome,
    key: str,
    authorization: MutationAuthorization,
) -> None:
    result = await warehouse.release(
        DepartmentRole.WAREHOUSE,
        case_id=case.id,
        reservation_id=reservation_id(reserve),
        idempotency_key=f"{key}:release",
        authorization=authorization,
        compensates_action_id=reserve.action_id,
    )
    if result.state == "SUCCEEDED":
        await store.escalate(case, "REPLACEMENT_ABORTED_STOCK_RELEASED")
    elif result.state == "FAILED_KNOWN":
        await store.escalate(case, "STOCK_RELEASE_FAILED")


async def execute_remedy(
    store: ComplaintStore,
    case: Case,
    issue: CaseIssue,
    proposal: Proposal,
    agreement: Agreement,
    policy: Policy,
    failures: FailureInjector,
) -> None:
    session = store.session
    order_row = await session.scalar(
        select(Order).where(Order.id == issue.order_id).with_for_update(key_share=True)
    )
    if order_row is None:
        raise ComplaintNotFound("Order not found.")
    order = await OrderDepartment(session).get_order(
        DepartmentRole.ORDER, order_number=order_row.order_number
    )
    if order is None:
        raise ComplaintNotFound("Order not found.")
    line = next((line for line in order.lines if line.id == issue.order_line_id), None)
    key = f"complaint:{case.id}:{proposal.proposal_id}"
    replacement = proposal.remedy == Remedy.REPLACEMENT
    effect_key = f"{key}:shipment" if replacement else f"{key}:refund"
    authorization = MutationAuthorization(str(agreement.decision_id), str(proposal.proposal_id))
    warehouse = WarehouseDepartment(session, failures=failures)
    reserve = await get_action_status(session, f"{key}:reserve")
    effect = await get_action_status(session, effect_key)
    reserved = reserve is not None and reserve.state == "SUCCEEDED"
    aborted = await store.latest(case, "case.replacement_aborted")

    if aborted is not None and reserve is not None and reserved:
        await compensate(store, case, warehouse, reserve, key, authorization)
        return

    recovering_effect = effect is not None and effect.state in {"SUCCEEDED", "OUTCOME_UNKNOWN"}
    recovering_reserve = reserve is not None and reserve.state == "OUTCOME_UNKNOWN"
    if not recovering_effect and not recovering_reserve:
        snapshot = await investigate(
            session,
            case,
            issue,
            order,
            line,
            now=store.now,
            waiver_skus=policy.demo_damage_waiver_skus,
            own_reserved=(issue.quantity or 0) if reserved else 0,
        )
        decision = evaluate(snapshot.facts, policy)
        await store.append(
            case,
            "case.policy_rechecked",
            {
                "decision": decision.model_dump(mode="json"),
                "evidence_id": str(snapshot.evidence_id),
            },
        )
        refreshed = make_proposal(issue, snapshot, proposal.remedy)
        fields = {"proposal_id"}
        if proposal.remedy not in decision.permitted_remedies or (
            refreshed.model_dump(exclude=fields) != proposal.model_dump(exclude=fields)
        ):
            if reserve is not None and reserved:
                await store.append(case, "case.replacement_aborted", {"reason": "PROPOSAL_CHANGED"})
                await compensate(store, case, warehouse, reserve, key, authorization)
            else:
                await store.escalate(case, "PROPOSAL_CHANGED", str(snapshot.evidence_id))
            return

    if replacement and line is not None and proposal.quantity is not None:
        reserve = await warehouse.reserve(
            DepartmentRole.WAREHOUSE,
            case_id=case.id,
            sku=line.sku,
            quantity=proposal.quantity,
            idempotency_key=f"{key}:reserve",
            authorization=authorization,
        )
        if reserve.state == "FAILED_KNOWN":
            await store.escalate(case, reserve.error_code or "RESERVATION_FAILED")
        if reserve.state != "SUCCEEDED" or recovering_reserve:
            return

        outcome = await DeliveryDepartment(session, failures=failures).create_replacement_shipment(
            DepartmentRole.DELIVERY,
            case_id=case.id,
            order_id=order.id,
            reservation_id=reservation_id(reserve),
            idempotency_key=effect_key,
            authorization=authorization,
        )
        if outcome.state == "FAILED_KNOWN":
            await store.append(
                case,
                "case.replacement_aborted",
                {
                    "reason": outcome.error_code or "SHIPMENT_FAILED",
                },
            )
            await compensate(store, case, warehouse, reserve, key, authorization)
            return
    elif proposal.remedy in REFUNDS and proposal.payment_id is not None:
        outcome = await FinanceDepartment(session, failures=failures).refund(
            DepartmentRole.FINANCE,
            case_id=case.id,
            payment_id=proposal.payment_id,
            # an item refund names its line; a delivery fee refund is against the order
            scope=RefundScope.ITEM if proposal.order_line_id else RefundScope.ORDER,
            amount_minor=proposal.amount_minor,
            currency=proposal.currency,
            order_line_id=proposal.order_line_id,
            idempotency_key=effect_key,
            authorization=authorization,
        )
    else:
        await store.escalate(case, "INVALID_AGREED_REMEDY")
        return

    if outcome.state == "SUCCEEDED":
        await store.move(case, CaseState.RESOLVED)
    elif outcome.state == "FAILED_KNOWN":
        await store.escalate(case, outcome.error_code or "REMEDY_EXECUTION_FAILED")
