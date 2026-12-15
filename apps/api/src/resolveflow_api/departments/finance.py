"""Finance reads and idempotent refund execution."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.actions import (
    ActionExecutor,
    ActionOutcome,
    MutationAuthorization,
    OperationRejectedError,
)
from resolveflow_api.departments.capabilities import (
    Capability,
    DepartmentRole,
    require_capability,
)
from resolveflow_api.departments.common import require_case, require_case_order, require_positive
from resolveflow_api.failures import NO_FAILURES, FailureInjector
from resolveflow_api.models import OrderLine, Payment, Refund


class RefundScope(StrEnum):
    """What the customer asked to be refunded. There is deliberately no default."""

    ITEM = "item"  # one order line, capped at that line's value
    ORDER = "order"  # the whole order, capped at the captured payment


@dataclass(frozen=True)
class PaymentView:
    id: uuid.UUID
    order_id: uuid.UUID
    amount_minor: int
    refunded_minor: int
    refundable_minor: int
    currency: str
    status: str
    method_masked: str


class FinanceDepartment:
    def __init__(
        self,
        session: AsyncSession,
        *,
        failures: FailureInjector = NO_FAILURES,
    ) -> None:
        self.session = session
        self.executor = ActionExecutor(session, failures=failures)

    async def get_payment(
        self,
        role: DepartmentRole,
        *,
        payment_id: uuid.UUID,
    ) -> PaymentView | None:
        require_capability(role, Capability.PAYMENT_READ)
        payment = await self.session.get(Payment, payment_id)
        if payment is None:
            return None
        return self._payment_view(payment)

    async def refund(
        self,
        role: DepartmentRole,
        *,
        case_id: uuid.UUID,
        payment_id: uuid.UUID,
        scope: RefundScope,
        amount_minor: int,
        currency: str,
        idempotency_key: str,
        authorization: MutationAuthorization,
        order_line_id: uuid.UUID | None = None,
    ) -> ActionOutcome:
        require_capability(role, Capability.REFUND_CREATE)
        require_positive(amount_minor, "amount_minor")
        if scope is RefundScope.ITEM and order_line_id is None:
            raise ValueError("An item refund must name the order line.")
        if scope is RefundScope.ORDER and order_line_id is not None:
            raise ValueError("A whole-order refund must not name an order line.")
        normalized_currency = currency.upper()
        if len(normalized_currency) != 3:
            raise ValueError("currency must be a three-letter ISO code.")
        params = {
            "payment_id": str(payment_id),
            "scope": scope.value,
            "order_line_id": str(order_line_id) if order_line_id else None,
            "amount_minor": amount_minor,
            "currency": normalized_currency,
        }

        async def effect() -> dict[str, object]:
            payment = (
                await self.session.execute(
                    select(Payment)
                    .where(Payment.id == payment_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalar_one_or_none()
            if payment is None:
                raise OperationRejectedError("PAYMENT_NOT_FOUND", "The payment does not exist.")
            await require_case_order(
                self.session,
                case_id=case_id,
                order_id=payment.order_id,
            )
            if payment.status not in {"CAPTURED", "REFUNDED_PARTIAL"}:
                raise OperationRejectedError(
                    "PAYMENT_NOT_REFUNDABLE",
                    "Only a captured payment with remaining value can be refunded.",
                )
            if payment.currency != normalized_currency:
                raise OperationRejectedError(
                    "CURRENCY_MISMATCH",
                    "The requested currency does not match the captured payment.",
                )
            refundable = payment.amount_minor - payment.refunded_minor
            if amount_minor > refundable:
                raise OperationRejectedError(
                    "REFUND_EXCEEDS_AVAILABLE",
                    "The requested refund exceeds the unrefunded captured amount.",
                )
            if order_line_id is not None:
                line = (
                    await self.session.execute(
                        select(OrderLine)
                        .where(OrderLine.id == order_line_id)
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )
                ).scalar_one_or_none()
                if line is None or line.order_id != payment.order_id:
                    raise OperationRejectedError(
                        "ORDER_LINE_MISMATCH",
                        "The affected order line does not belong to the payment's order.",
                    )
                refunded_for_line = (
                    await self.session.scalar(
                        select(func.coalesce(func.sum(Refund.amount_minor), 0)).where(
                            Refund.order_line_id == order_line_id
                        )
                    )
                    or 0
                )
                line_remaining = line.unit_price_minor * line.quantity - refunded_for_line
                if amount_minor > line_remaining:
                    raise OperationRejectedError(
                        "REFUND_EXCEEDS_LINE_VALUE",
                        "The refund exceeds the affected line's remaining value.",
                    )
            refund = Refund(
                payment_id=payment.id,
                order_line_id=order_line_id,
                amount_minor=amount_minor,
                currency=normalized_currency,
                status="SUCCEEDED",
                idempotency_key=idempotency_key.strip(),
            )
            self.session.add(refund)
            payment.refunded_minor += amount_minor
            payment.status = (
                "REFUNDED_FULL"
                if payment.refunded_minor == payment.amount_minor
                else "REFUNDED_PARTIAL"
            )
            await self.session.flush()
            return {
                "refund_id": str(refund.id),
                "payment_id": str(payment.id),
                "amount_minor": amount_minor,
                "currency": normalized_currency,
                "payment_status": payment.status,
            }

        async def reconcile() -> dict[str, object] | None:
            refund = (
                await self.session.execute(
                    select(Refund).where(Refund.idempotency_key == idempotency_key.strip())
                )
            ).scalar_one_or_none()
            if refund is None:
                return None
            payment = await self.session.get(Payment, refund.payment_id)
            return {
                "refund_id": str(refund.id),
                "payment_id": str(refund.payment_id),
                "amount_minor": refund.amount_minor,
                "currency": refund.currency,
                "payment_status": payment.status if payment else "UNKNOWN",
            }

        await require_case(self.session, case_id)
        return await self.executor.execute(
            case_id=case_id,
            action_type="refund",
            idempotency_key=idempotency_key,
            params=params,
            authorization=authorization,
            effect=effect,
            reconcile=reconcile,
        )

    @staticmethod
    def _payment_view(payment: Payment) -> PaymentView:
        return PaymentView(
            id=payment.id,
            order_id=payment.order_id,
            amount_minor=payment.amount_minor,
            refunded_minor=payment.refunded_minor,
            refundable_minor=payment.amount_minor - payment.refunded_minor,
            currency=payment.currency,
            status=payment.status,
            method_masked=payment.method_masked,
        )
